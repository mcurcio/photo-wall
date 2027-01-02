<!-- page-kind: knowledge -->
# 0071 — A Node plays by itself the videos that need no conversion

**Date:** 2027-01-01 · **Page kind:** knowledge · **Status:** built; not run on a real Pi. **Layer:** module. **Extends:** [0070](0070-videos-in-the-queue.md), where every clip came from a media service, with a second maker of clips, on the Pi.

## What it is for

- Owner, 2027-01-01 (guidance): "the node should aim to do as much natively as it can".
- Owner, same day (guidance): "I want one elegant solution where the pi is self-sufficient but Central can extend their capabilities".

[0045](0045-convert-only-what-does-not-fit.md) converts only what a Pi does not play. What it does play still goes through ffmpeg there, to lose its sound, its place and its time. That part needs no ffmpeg, no room for the file, and next to no memory: only the file's own tables change.

## How it goes

```mermaid
sequenceDiagram
    participant P as Player
    participant C as Content (on the Pi)
    participant I as Immich
    participant S as Media service, if there is one
    C->>I: the file's tables: a few small ranges
    alt a Pi plays it as it is
        C->>I: the pictures, once, for the clip's digest
        C->>P: the queue, with the clip in its place
        P->>C: GET the clip
        C->>I: the pictures again
        C-->>P: new tables, then the pictures, without the sound between them
    else it has to be converted
        C->>S: POST /v1/clip, as in 0070
    end
```

| Part | Knows |
|---|---|
| `media/work/hevc.py` | What a video stream says of itself: size, colour, level |
| `media/work/mp4.py` | A file's tables: what its video is like, where its pictures are, and the tables of a clean file with nothing else in it. Pure |
| `media/work/as_recorded.py` `AsRecorded` | `Clips`, as the service is: reads those tables, asks [0045](0045-convert-only-what-does-not-fit.md)'s own rule (`media/video_check.py`), and passes the pictures through |
| `appliance/content/making/clips.py` `OwnFirst` | The Pi's own maker first, then the service |

The queue, the Player and the service are as they were.

## The rules

1. **The Pi first.** A service is asked only for what the Pi said has to be converted, so giving a Node one never changes how a video it can play gets there.
2. **One rule for what a Pi plays:** the profile and the check of 0045. Content adds what a file must be for its tables to be trusted: one plain HEVC video, upright, shown from start to end, of ordinary colour. Anything it has not seen before counts as "has to be converted".
3. **The owner's original never reaches a Player,** as in 0045: only its pictures do. Sound, place, time and the phone's own notes stay behind.
4. **A clip is not kept.** The Pi remembers the tables it wrote for the last 32, about 300 kB each at most. After a restart they are gone: a clip that the Player then asks for is made again, a minute later at the earliest, and photos go on. So is one the library no longer has, which then ends as `gone`.
5. **A video that has to be converted is told from about a hundred kB of it,** and the Pi does not look again until the Node starts again. After three in a row the Node's own picks wait a minute each; what a person asks for does not.

Without a service a Node picks videos too, from now on. Those it cannot play are dropped. One that a person asked for stays, and says `needs-a-media-service`. Of a source of videos alone that brings only such, it says that none was found, and goes on looking.

## Costs and limits

- **Few phone videos qualify.** The Player plays 8-bit HEVC up to 1080p at 30 pictures a second and 32 MiB, upright. Recorded upright on a phone, a video is usually stored on its side with a note to turn it, and many phones record HDR: both have to be converted, and HDR is converted by nobody. How many of a real library qualify is not measured.
- **Each such clip comes from Immich twice:** once for its digest, which the Player checks, and once to be played. Nothing is stored in return.
- **Immich must answer ranges,** as it does for its own web player. Behind a server that does not, every video is left to the service.
- **Parsing is ours,** not a library's: about 500 lines, held against ffmpeg's reading of a dozen kinds of file, and against thousands of damaged ones. No library here reads these tables without bringing a decoder along. What it reads it only measures and copies.
- **Text inside the pictures stays,** as with 0045's repackaging: a stream can carry notes of its encoder between pictures. No phone is known to put a place there.
- **A source of videos alone is looked through at a video a minute** when none suits: a large one takes days, and starts again with the Node.
- **A damaged picture is not noticed** before the Player meets it; the conversion would have refused it.
- **Without a service, "needs a media service" is also said of a video nothing could convert.** HDR is one: the Pi does not tell the cases apart.
- **Converting on the Pi** is still open ([0070](0070-videos-in-the-queue.md)): it waits for a measurement on a Pi.
