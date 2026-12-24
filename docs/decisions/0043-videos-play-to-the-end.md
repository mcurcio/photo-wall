<!-- page-kind: decision -->
# 0043 — Videos play to the end: a turn's length comes from what it shows

**Date:** 2026-12-24 · **Page kind:** decision · **Status:** accepted by the owner, 2026-12-24 ([question 1](#question)); built, not yet seen on a Pi. **Layer:** module (the Planner's wall assignment, the continuation contract, the Player's video decode, one line of console text). **Builds on:** [0029](0029-render-planes.md) (video playback), [0032](0032-the-player-continues-centrals-plan.md) (what a Player plays when cut off), [0036](0036-home-frame-status-and-wall-actions.md) (Skip's rejoining rule, `cut_anchor`).

**Decision owner:** the owner. His words are quoted; everything else here is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "scene setting shave a photo duration time, but videos should (by default) play to completion and then transition. They shouldn’t need a separate duration setting" | owner, 2026-12-24, chat | guidance | this record. "Scene settings have a photo duration" is the reading of the first words. "By default" leaves room for an override later; none is proposed |
| "Only its Frame waits, then rejoins" | owner, 2026-12-24, decision card, to "Choose what the other Frames do while one Frame plays a video" | decision | [question 1](#question) |

## Today

A Scene's **Each photo shows for** (`cycle_seconds`) sets every turn, on every Frame, whatever is shown. The Runtime lays the turns out first; the Planner then picks a photo or video for each. So a video longer than the turn is cut, and a shorter one starts again from its beginning until the turn ends (`contracts/models.py` `Layer.position`, `player/decode.py`).

| Turn 30 s | Today | Proposed |
|---|---|---|
| 62 s video | cut at 30 s | plays 62 s |
| 10 s video | plays three times | plays once, then the next photo |

## Decision

**The Runtime keeps the Scene's rhythm; the Planner gives a video its own length.** The Runtime never learns what a turn shows, so it stays free of media facts. Each placement carries its own end:

1. **A photo** ends at its turn's end, as today.
2. **A video** ends at its start plus its copy's duration. The Scene's transition into what follows happens over the video's last seconds, so its last frame is reached as the next picture is fully in.
3. **After a video**, the Frame's next picture starts at once. If it is a photo, it ends where the Frame rejoins the Scene's rhythm: the end of the turn the video ended in when at least half a turn is left, else the end of the turn after. This is Skip's rule (`central/wall_actions/policy.py` `cut_anchor`), used again, not copied. If it is a video, rule 2 applies.
4. **Other Frames are not touched** ([question 1](#question)).

A Scene of videos only therefore plays them one after another, each in full, and **Each photo shows for** has no effect on it. A Frame whose only choice is one video plays it again from the start, through the Scene's transition.

### When a video does not finish

| Case | What happens |
|---|---|
| A Schedule's time ends, Finish is pressed, or a Scene plays once | The video plays to its end over what comes next, unless that has precedence on the Frame (as another Schedule of the same priority has) |
| A person chose the end (Show now "until") | Cut at that moment, as today: the end chosen is the end kept |
| The Scene has an ending on that Frame | Cut when the ending starts; covered by it when Finish came after the video was offered |
| Skip, Cancel, Pause, or another show on top | As today. A video a Skip brings plays to its end too |
| A child Scene ends | Its video ends with it: the Runtime keeps no record of an ended child |
| The next picture on the Frame was already offered | Another picture is taken; the video only when the Frame would stay empty, cut short. A video brought back with Previous was asked for, so it is taken, and cut there |
| Finish, and the photo after a video has not started | That photo ends with the Run's last turn |

### No new setting, no migration

`Scene` is unchanged. The console's field keeps its label, with the hint "Videos play to the end."

## How it fits the code

| Piece | Change |
|---|---|
| `central/catalog.py` `Candidate`, the pool reads | carry a video's duration, so an unprepared video is planned at its length; the prepared copy's wins once it exists |
| `central/wall_plan/video_turns.py` | the rejoining rule and the id of the picture after a video (prefix `after-video-`), worked out from the video's id and the turn it ends with, so every pass finds an offered one again |
| `central/wall_plan/assignment.py` | the walk goes from a list fixed up front to a queue ordered by start: a video sets its Run's later turns aside and queues the slot after it. A photo never being on two Frames at once is judged over the placement's own span |
| `central/planner.py` `_apply_videos` | what Central offered is the fact: an offered layer is never set aside, the picture after an offered video is found by its id, and only turns not offered yet are set aside or added. A video whose own turn is over stays while it is in its Player's latest offer, and a turn whose video is over is never planned again under its id |
| `central/runtime.py` `Intent` | three facts for the Planner, not served: the Scene's seconds, the transition's lead, and the latest a video may play to |
| `contracts/continuation.py` | a slot lasts its own picture, read from the plan's layer, so a Player cut off from Central plays videos in full too. No field was added; the slot's number is now readable in its layer's id |
| `player/decode.py`, `Layer.position` | a video holds its last frame rather than starting again |

Central and the Player are released together: the continuation's slots are worked out on both sides.

## Costs and limits

- The photo after a video shows for between half and one and a half times the Scene's seconds.
- A single video that filled a long turn used to loop with no visible join. It now passes through the Scene's transition each time.
- Videos over 300 s are still left out of the library's pools ([media module](../module-media.md)), so no video holds a Frame for more than five minutes.
- Two videos in a row decode two at once during the transition. The bench measured room for this ([0029](0029-render-planes.md)), but the join has not been checked on the fireplace TV.
- Roadmap 5b planned to cap videos at 30 seconds. That contradicts playing to the end, so the cap is gone; the share of videos in a slideshow stays in 5b.
- A plan holds at most 2,048 pictures after videos; past that, far ahead, a video is drafted at its turn's length and planned again before it is offered.
- Pausing a video holds the Frame on it, and once it has played out, on its last frame.
- While a Player is cut off and still downloading, a change in what it holds can move later slots of a list with videos; those already made stand.

## Question

1. **What do the other Frames do while one plays a video?** Answered 2026-12-24: only the video's Frame waits, then rejoins the rhythm. Not taken: never rejoining (every photo gets its exact time, but the Frame changes out of step for the rest of the show), and the whole Scene waiting (Frames always change together, but one video holds the whole wall, and the Runtime would have to know what the Planner picked).

## Evidence

`tests/test_planner_video.py` runs the Runtime and the Planner pass after pass, on random walls too, with and without Skip, Previous and Never show: nothing offered vanishes or changes, and a Frame has no gap and no overlap; `tests/test_continuation.py` covers a Player cut off. **NOT RUN:** the [render bench](../runbook.md#the-render-bench-and-pi-testing-before-merge), and a look at the join between two videos on a real screen.
