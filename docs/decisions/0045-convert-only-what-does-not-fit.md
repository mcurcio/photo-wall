<!-- page-kind: decision -->
# 0045 — Videos: convert only what the Pi cannot play

**Date:** 2026-12-30 · **Page kind:** decision · **Status:** the owner answered both questions, 2026-12-29; [steps 1 and 2](#steps) built, 3 and 4 not built. **Layer:** system (how a video becomes what a Frame plays, and who states what that is). **Builds on:** [0029](0029-render-planes.md) (HEVC decoded in hardware, one copy per video) and [0034](0034-central-schema-consolidation.md) (one worker, one rescue).

**Decision owner:** the owner. The owner's words are quoted; everything else here is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "Why do the videos need converting at all?" | owner, 2026-12-25, chat | question | the check below |
| "Let's do it intelligently and only transcode what is needed for the target use case" | owner, 2026-12-25, chat | guidance | this record |
| "As large as its biggest Frame, up to 4K", if the Pi's drawing test passes | picked, worded by the agent, 2026-12-29, to "How large may a video on the wall be?" | guidance | step 3; until then today's 1080p limit |
| "One shared definition in code" | picked, worded by the agent, 2026-12-29, to "Who says what a Pi can play?" | guidance | `contracts/playback_profile.py` |

## The problem

Every video was encoded again, whatever it was: slow, a loss of quality, and pointless for a phone's HEVC recording that the Pi plays as it is. Six ran at once, and together could use more memory than the worker had. A worker killed that way left its jobs to the rescue, which published them again at the same attempt, so they killed the next worker too, without end. And a conversion had 180 seconds, so a longer video could fail only for being long.

## The shape

One **playback profile** states what a Player plays. The worker checks each video against it once and one of three things happens:

| Outcome | When | What is made |
|---|---|---|
| **Repackage** | it fits the profile | the same pictures, bit for bit, in a clean MP4: one stream, no sound, no place or other metadata |
| **Convert** | anything does not fit | encoded to fit, as before, with every reason recorded |
| **Refuse** | HDR, damaged, or over an acceptance limit | nothing; the reason, as before |

This is the direct play, remux and transcode split of Jellyfin and Plex, less direct play: a Player is never handed the owner's original, which carries its place and its sound.

```ts
interface PlaybackProfile {        // contracts/playback_profile.py; PI_5 is the one instance
  codec: "hevc"; codec_profile: "Main"; pixel_format: "yuv420p"; full_range: false;
  max_level: number;               // 4.1
  long_edge: number;               // 1920
  max_pixels: number;              // 2,073,600, in any shape
  max_fps: number;                 // 30
  max_bytes: number;               // 32 MiB: six one-minute videos fit the Pi's 192 MiB cache
  max_keyframe_gap: Seconds;       // 4: how far off a Player may join a playing video
}
// media/video_check.py; pure. () fits, so repackage; else why it must be converted.
function mismatches(video: VideoFacts, profile: PlaybackProfile, ...): Mismatch[];
```

The 32 MiB and 4 s are first values, not measurements.

Design rules:

1. **One definition.** The video recipe holds the profile, the output check judges the copy's format, size and frame rate by it, and the Player picks its decoder by its codec. The profile is part of a copy's name, so changing a limit judges and makes every video again. A raised limit also needs what it rests on: the Pi's media cache for `max_bytes`, and the worker's memory for a larger picture (a 4K conversion fails under today's 2 GiB).
2. **A conversion runs alone.** At most one runs, over every worker, and those waiting hold no slot, so photos and repackaging carry on beside it.
3. **Work stops when it stalls, not when it is long.** Converting, and checking every picture of a copy, run for as long as new pictures appear, and stop after 60 seconds without one.

## How a conversion waits its turn

A job type may name a **lane** (`Delivery.lane`). `PrepareMedia` starts as any job does; when its check says convert, its handler raises `RunAlone`, and the runtime publishes the job again holding procrastinate's own `lock`, named for the lane. Procrastinate runs one job per lock and leaves the rest queued (`procrastinate_fetch_job_v2`), so there is no second worker, queue or semaphore. A copy that waits for a later time never stands in the lane, and one whose worker died goes ahead of it.

## A job that kills its worker

The rescue publishes a dead worker's `PrepareMedia` again **in the lane**, with the death counted; after a second death it ends `terminal`, `worker_died`. Several jobs may be running when a worker dies and nothing says which one did it, so each is tried again alone: a second death is then its own. So a job with a death counted always runs alone, and a request does not start it again (`retry_terminal` does not reach `worker_died`). A stopping worker cancels the conversion it is running and publishes it again, unblamed; any other job that outlasts the stop is killed and counted, which costs it one run alone.

## Costs

- **Every video is prepared once more** (`VideoRecipe` version 5), one conversion at a time. Until its new copy is made, a video cannot show.
- A video that must be converted is **fetched twice** from Immich: once for the check, once when its turn comes. Nothing is held while it waits. One asked for again during its conversion is fetched once more, and finds the finished copy when its turn comes.
- **A long or busy video is converted more coarsely.** The encoder's rate is capped so that the copy stays under 32 MiB: about 3.6 Mbit/s for one minute, 0.7 for five. Before, such a copy could be too heavy for the Pi's cache and never show. A copy a little over the limit is kept, not refused.
- **A long conversion holds back the others.** A failed one does not: it leaves the lane.
- A repackaged copy may be **larger** than a conversion would have been, up to 32 MiB.
- A clip above 32 MiB is converted even when all else fits: about half a minute of a phone's 1080p at its usual 8 Mbit/s or so. Six such videos, the one playing and five minutes ahead, fill the Pi's 192 MiB cache; a longer video could weigh more, which step 3 looks at.
- A worker that dies twice for a reason of its own while a conversion runs fails that video until its recipe changes.
- Jobs of types with no lane are rescued without limit, as before.

## Steps

| Step | What | State |
|---|---|---|
| 1 | Conversions one at a time, no endless re-queue, no fixed time limit | built |
| 2 | Repackage what fits; each copy records why it was converted ([how to count them](../runbook.md#why-videos-were-converted)) | built |
| 3 | A bench test of 4K drawing, 60 frames a second and a larger media cache on the Pi, then the profile's limits raised to what passes, with the worker's memory; the size then follows the biggest Frame that shows the video | not built |
| 4 | The Player turns an upright phone recording, which is stored on its side, so it need not be converted | not built |

HDR videos are still refused; showing them is separate work.

## Not taken

- **The cluster's GPU for encoding.** Worth another look only if step 2's count shows that many videos still need converting.
- **Immich's own converted copies.** Its settings serve browsers, not this decoder.
- **H.264 on the Pi.** The Pi 5 has no hardware decoder for it.
