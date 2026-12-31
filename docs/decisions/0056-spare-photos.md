<!-- page-kind: decision -->
# 0056 — Spare photos: a cut-off Frame has more to show

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** proposed; merging it accepts it. Not yet seen on a Pi. **Layer:** module (the continuation, Central's Planner and wall plan, the Player's executor). **Builds on:** [0032](0032-the-player-continues-centrals-plan.md) (the continuation), [0054](0054-pace.md) (what a Player reads).

**Decision owner:** the owner.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "I also like the idea of self sufficient pi's, but I want to get meaty implementation PRs in the morning and not just design proposals." | owner, 2026-12-31 | guidance |
| Cut off, a Frame cycles "its own next photos", "as many as it has downloaded, at the Scene's pace, never a photo another Frame is using" | owner's pick, 2026-11-15 (0032 Q1) | guidance |
| "Never show the same photo on two frames at the same time" | owner, 2026-10-11 | owner statement |

## What a person sees

With Central gone, a Frame repeats the photos Central's plan had already given it, about five minutes of them. At an hour a photo **that is one photo, for the whole outage**. It now also shows again photos it showed before, the longest unseen first.

| A photo lasts | Before, cut off | Now, in a Source with photos to spare |
|---|---|---|
| 10 s | about 30 photos, then again | up to 12 shown earlier, then the 30, then again |
| 30 s | about 10, then again | up to 12 shown earlier, then the 10, then again |
| 1 hour | 1 | up to 12 shown earlier, then that one: half a day before one repeats |

A wall that needs all its photos within the hour gets none: a fast Scene over a small Source stays as it was. A Frame new to a Scene has none yet, and gains one each time a photo changes.

## Design rules

1. **A spare is a photo the Frame has shown.** Central picks it from the shown history and judges it again each pass: still in the Scene's Sources, not on the Never show list, its copy made, and it fits. No copy is made for a spare.
2. **Never a photo another Frame uses, spares included.** They join the Frame's continuation, so the wall plan stays the one owner of who may show what: given only after every Frame has its own next photos, and held off other Frames while an offer lists them.
3. **A spare never costs a planned photo.** Not its place on the wall (spares come from what the wall has left over), nor its room on the Pi (nothing keeps a spare's file, so a planned photo's download takes its room first).

## How it works

| Piece | What it does |
|---|---|
| `Continuation.spares`, `SparePhoto` (`contracts/models.py`) | The spares in the order they play, each a copy, its crop and its after-state, under an id that stays the same from plan to plan. |
| `continuation_sources` (`contracts/continuation.py`) | Every photo a continuation cycles, in the order of a round. Central and the Player both read it there. |
| `ShownHistory.last_shown_in` | What each Frame showed last in each Scene, whichever pass. Migration 160 adds its index. |
| `central/wall_plan/spares.py` | How many: a quarter of the photos that fit the Frame and are not on the wall this hour, split between the Frames that draw on those Sources, at most 12 a Frame. What fits is counted by a photo's size, so it includes photos with no copy yet. |
| `continuation_lists` | Makes every list, then deals spares one per Frame in turn, by the same test. |
| The Player (`player/executor.py`) | Shows a spare only when it still has the copy. It never downloads or reports one. A spare about to show is pinned until its turn is over; if its file went first, its turn shows another photo. |

**When the plan changes.** Other spares alone make no new offer: the next offer brings them. One that is no longer allowed leaves at once, and a Frame that may list more gets them at once.

**Which Scenes.** Not one of hand-placed photos (they are all it has), nor One video leads (its Frames repeat the same steps together, and spares would part them). Photos only: six videos fill a Pi's cache.

**Older Pis.** Central sends spares, and holds photos for them, only for a Player that says it reads them (`spare_photos`). Central and the Pis can be updated in any order.

## Costs and limits

- Photos listed as spares stay off other Frames while the offer stands, also for a Pi that is switched off but still bound.
- Each planning pass reads more: the last shown photos, their copies, which are still in the Sources, and how many fit (about 20 ms for 25,000 photos, once for the Frames of one shape on the same Sources). A read that fails leaves the spares out and the plan as it was, with a warning in Central's log.
- A plan grows by about 400 bytes a spare.
- The Pi keeps what fits its cache (192 MB) and drops the photos used longest ago first. How many of the 12 a Pi still has is not measured.
- A spare shown during an outage is not written to the shown history, so it may come back soon after.
- A continuation begins at the Run's next turn, which Central must know: with a photo longer than an hour a plan may have none until its end is near, as before.
- A Pi that restarts while Central is gone still shows nothing: a diskless Pi keeps nothing. That needs the owner's answer on where a Pi's setup is kept.

## Considered and not taken

- **A longer plan.** It makes copies for every Frame an hour ahead, fixes what plays an hour ahead, and at an hour a photo gives one photo more.
- **The Pi chooses from what it has.** It would make a content decision of its own (against 0017 C1) and could show a photo another Frame has.
- **The next photos in the Scene's order.** They have no copies yet, and showing them would use up photos nobody has seen.
