<!-- page-kind: decision -->
# 0043 — Videos play to the end: a turn's length comes from what it shows

**Date:** 2026-12-24 · **Page kind:** decision · **Status:** proposed, not built; [question 1](#questions) is with the owner. **Layer:** module (the Planner's wall assignment, the continuation contract, the Player's video decode, one line of console text). **Builds on:** [0029](0029-render-planes.md) (video playback), [0032](0032-the-player-continues-centrals-plan.md) (what a Player plays when cut off), [0036](0036-home-frame-status-and-wall-actions.md) (Skip's rejoining rule, `cut_anchor`).

**Decision owner:** the owner. His words are quoted; everything else here is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "scene setting shave a photo duration time, but videos should (by default) play to completion and then transition. They shouldn’t need a separate duration setting" | owner, 2026-12-24, chat | guidance | this record. "Scene settings have a photo duration" is the reading of the first words. "By default" leaves room for an override later; none is proposed |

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
4. **Other Frames are not touched** (question 1).

A Scene of videos only therefore plays them one after another, each in full, and **Each photo shows for** has no effect on it. A Frame whose only choice is one video plays it again from the start, through the Scene's transition.

### When a video does not finish

| Case | What happens |
|---|---|
| A Schedule's time ends, or Finish is pressed | The video plays to its end, as the running turn does today, unless another show with precedence takes the Frame |
| A person chose the end (Show now "until") | Cut at that moment, as today: the end chosen is the end kept |
| The Scene has an ending on that Frame | Cut when the ending starts |
| Skip, Cancel, or another show on top | As today |
| A Scene that plays once | Its one turn lasts until its video ends |

### No new setting, no migration

`Scene` is unchanged. The console's field keeps its label, with the hint "Videos play to the end."

## How it fits the code

| Piece | Change |
|---|---|
| `central/catalog.py` `Candidate` | carries a video's duration, so an unprepared video can be planned tentatively; the prepared copy's duration wins once it exists |
| `central/wall_plan/assignment.py` | `Placed` gains `end`. The walk goes from a list fixed up front to a queue ordered by start: placing a video sets aside the same Run's later turns on that Frame that start before its end, and queues the slot that follows it. The rule that a photo is never on two Frames at once is judged over the placement's own span |
| Identity | the slot after a video is `successor_id(<the video's assignment id>, "after-video")`, so every pass derives the same id. A video already offered is fixed, and sets the same turns aside in later passes |
| A layer already offered | wins: a video that would run into one is not taken for that slot |
| `central/planner.py` | an offered video whose Run completed is kept to its end; one whose Run was cancelled is withdrawn. This needs the Runtime's view to say whether an end was chosen by a person |
| Skip, Pause, Never show | read the turn a Frame really has, a video's included, not the Runtime's |
| `contracts/continuation.py`, `Continuation` | each listed picture carries its own seconds, so a Player cut off from Central also plays videos in full. Today every slot has the same length |
| `player/decode.py`, `Layer.position` | a video holds its last frame rather than starting again, so its first frame never flashes during the transition |

The continuation change alters what Central sends, so Central and the Player are released together.

## Costs and limits

- With question 1's recommendation, the photo after a video shows for between half and one and a half times the Scene's seconds.
- A single video that filled a long turn used to loop with no visible join. It now passes through the Scene's transition each time.
- Videos over 300 s are still left out of the library's pools ([media module](../module-media.md)), so no video holds a Frame for more than five minutes.
- Two videos in a row decode two at once during the transition. The bench measured room for this ([0029](0029-render-planes.md)), but the join has not been checked on the fireplace TV.
- Roadmap 5b still says videos are "capped at 30 seconds". That contradicts playing to completion; this record drops the cap from 5b when accepted. The share of videos in a slideshow stays in 5b.

## Questions

1. **What do the other Frames do while one plays a video?** General guidance. Recommended: only the video's Frame waits, then rejoins the rhythm. The alternatives: only its Frame waits and never rejoins (every photo gets its exact time, but the Frame changes out of step for the rest of the show), or the whole Scene waits (Frames always change together, but one video holds the whole wall, and the Runtime would have to know what the Planner picked).

## Build order

1. The contract and the Player: a video holds its last frame; each continued picture has its own seconds.
2. The Planner: a video's own end, the slot after it, the wall actions, and a video that outlives its show.
3. The console hint, the [requirements](../requirements.md), the [Planner](../module-planner.md) and [Runtime](../module-runtime.md) pages, and roadmap 5b.

**Acceptance:** Planner tests for a video longer than a turn, shorter than one, two in a row, one video alone, a video on one of three Frames, and the same ids across passes; tests for each row of [When a video does not finish](#when-a-video-does-not-finish); a contract test that Central and the Player name the same continued slot with mixed lengths; then the render bench and a look at the join on the fireplace TV.
