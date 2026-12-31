<!-- page-kind: decision -->
# 0058 — A covered show rests

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** proposed; merging it accepts it. Built with this record; not yet seen on a Pi. **Layer:** module (Central's Planner, one part of the plan a Player is sent, the Player's stack of shows). **Builds:** the first step of [0044](0044-content-decides-time-and-central-claims-players.md) (accepted by the owner 2026-12-29). **Amends:** [0032](0032-the-player-continues-centrals-plan.md), [0043](0043-videos-play-to-the-end.md), [0054](0054-pace.md), [0056](0056-spare-photos.md).

**Decision owner:** the owner.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "This idea of the background Christmas show interfering with the actual playing videos is an obvious bug in the theory of the system." | owner, 2026-12-24 | guidance |
| "Rest", with "Only visible content matters." (what a covered show does) | owner, 2026-12-29 | guidance |
| "I approve of this design" (0044: "Resting: it plays nothing and keeps only its next picture ready, which starts from its beginning when uncovered") | owner, 2026-12-29 | approval |

## What is wrong now

A show beneath another is planned as if it were seen. On one Frame, short videos over hour-long photos:

| What the covered show does today | What it costs the one you see |
|---|---|
| Its hour-long photo lies in the same plan | The plan stays valid for the hour, which is how the videos dropped off the wall on 23 December ([PR 179](https://github.com/mcurcio/photo-wall/pull/179) clears old plans; the photo still lies there) |
| A Frame repeats its show while Central is away only past the last layer of its plan | Cut off from Central, the videos stop after five minutes and the hour-long photo shows |
| It takes photos, copies, plan entries and decoders all the time | Fewer are left for what is seen, and a plan past its limit is cut for both |
| It fades through | It flashes between two photos of a show that fades through black |

## What a person sees

- A show you cannot see stops. When the one above it ends, it goes on with its **next** picture, from that picture's beginning.
- In step, that picture lasts until the Frame can change with the others again, half to one and a half times the Scene's seconds: the rule after a video (0043).
- Cut off from Central, the show on top repeats its pictures for as long as it is on, also over a background show. At its known end the show beneath takes over.
- If the top show has nothing it can show on a Frame, the show beneath plays there, as it does now; Central there or not.

## Design rules

1. **What the Player holds is the fact.** A Run rests on a Frame only once its Player has the picture to go on with, and has shown the one above. Until then, and whenever either stops being true, it is planned as today. A Player that does not know resting shows therefore never rests one.
2. **A resting show is outside the timed plan.** It has no layers there, so its length, count and limits cannot reach another show. One picture is laid in the last minute before a known end.
3. **The Player decides that a show is uncovered; Central decides what it shows.** With Central there, its own layers take over.

## The shape

```mermaid
flowchart LR
  R[Runtime: Runs and precedence] --> C[which Run is beneath, where, until when]
  H[What the Player holds and has shown] --> C
  C --> P[Planner: no layers while resting, a picture at the end]
  P --> PL[Plan: layers and continuations of what is seen, and the resting shows]
  PL --> S[Player's stack: plays a resting show when nothing above it covers it]
  S --> H
```

| Piece | Takes | Gives | Never |
|---|---|---|---|
| `central/planner_resting.py` (new, pure) | the timeline's Intents, the offered layers, the shown history, the resting pictures each Player was offered and holds | the timeline without the turns nobody sees; each covered Run, until when, and how it comes back | chooses a photo |
| `central/planner.py`, `planner_paced.py` | that timeline | a resting picture for each covered Run; the picture at the end of the rest | plans a turn nobody sees |
| the walk (`central/wall_plan/assignment.py`) | one slot for each covered Run and Frame, after the seen shows' next five minutes and before the rest of their hour | the resting picture, held off every other Frame | |
| `Plan.resting` (`contracts/models.py`) | | the shows held beneath | sent to a Player that did not offer `resting_shows` |
| `player/stack.py` (new, pure) | an Output's layers, continuations and resting shows, and what can play | the instant each resting show plays from | reads files, draws |

```ts
interface RestingShow {        // one covered Run on one Output
  output_id: OutputId;
  run_id: RunId;
  picture: Layer;              // its next picture at its own length; times count from when it is uncovered
  seconds: number;             // then, with no word from Central, it repeats: a continuation's fields
  lead: number; fade_in: number; fade_out: number;
  until: ShowTime | null;      // when its Run ends
  spares: SparePhoto[];        // 0056
  dark: { start: ShowTime; until: ShowTime | null } | null;  // black above it then: it is not uncovered in it
}
```

**Covered.** On a Frame a Run becomes covered when a picture of a Run of greater precedence is reported seen there, or black above it has faded in. A PNG or a see-through layer covers nothing. No timer ends it: it stays covered until everything above has ended by the timeline, or until its Player reports the resting picture itself seen. The Player alone knows that nothing above can play, so its word is the event, and a show above whose pictures all fail never begins a cover. This is per Run, as 0044's Queue is, so a child Scene rests its own parent too.

**Resting.** A covered Run is given a resting picture first. When its Player reports that it holds the file, the next plan withdraws the Run's layers there.

**Until when.** The end of everything above it: the timeline's turns and the pictures already offered, so a video that runs past its Run's end, and a pause that outlasts it, count. Less the last fade-out. The picture for that instant is laid in the last minute, when what is above it is long settled, by the path a video's end takes (0043), or a pause's (0054). When a person stops the show above, the next pass lays the picture from then.

**Which picture.** One, held from when it is next (0044): no other Frame is given it from then on. A Frame that already has it in its next five minutes shows it out. It stays the same one while it is allowed and fits. The last picture is the one Central lays when the rest ends, unless One video leads needs one that fits what is left of a step. Its Source must have two photos that fit for each Frame it is seen on, and one for each Frame where it rests. With fewer, none is held and the Run is planned as today: holding one would freeze a show you see. This is asked before a Run rests, not again while it does. If its picture can no longer be shown and no other can be held, the Run is back in the plan in that same pass, so something of it always stands beneath.

**On the Player.** Each Output has a stack: the plan's layers and continuations, then its resting shows. The topmost resting show plays from the instant nothing opaque above it can play: at the known end, or at once when that fails. The Player holds the picture's file and decodes it only in the last seconds before it shows, so a sudden failure above shows about a second of nothing first. Once playing, a picture is not swapped by a new plan. Covered again, the show rests again once what covers it is seen. A resting picture is reported as shown when it is seen; Central then lays the same picture from the instant it began.

**Black above.** A black Scene has nothing to repeat, so it is stated with the resting show (`dark`), and a Frame meant to be dark stays dark while Central is away.

**When a plan is sent again.** For another resting picture, yes; for other spares alone, no (0056).

## Costs and limits

- After a short interruption an hour-long photo does not come back; the next one does. This holds for a child Scene over its parent too.
- For its first half minute or so a show overlaps the one beneath: until it is seen, the next picture is on the Pi, and Central has planned again. In the last minute before its end, the next picture is in the plan.
- If Central is lost in that first half minute, the Pi still has the plan of today: when the top show's five minutes of pictures are over, the hour-long photo beneath takes the Frame until Central is back. Once the show beneath rests, the top one repeats instead.
- After a short interruption, a video beneath may be cut where it meets a picture Central had offered before the rest, for the five minutes those reach. A video that fits is chosen first, so this needs a Source of long videos alone.
- Stopped by a person, a video beneath starts at the stop and appears about a second in, when the plan arrives.
- Under a show that fades through black there is now black, not the show beneath.
- When everything above fails at once, the Frame is blank for about a second.
- A continuation above a resting show ends at its Run's known end even past the plan's hour. Elsewhere it still repeats until Central is back.
- A resting show keeps one photo from the others for as long as it rests.
- Two shows seen on different Frames still share one plan's limits.
- 0044's full Queue, where the Player times every picture of the show on top as well, is not built: Central still times those. It comes with shows made on a Pi (0044's step 3), which brings a second sender.

## Review

One adversarial review before any code, and one narrow second look found eight serious faults in the first drafts: a rest that never ended when the show above had nothing left to show, a picture that was not held, libraries it left with none, a flash of black, black Scenes and child Scenes left out, a video running past its Run's end, a rest that came and went while pictures failed, and a dark Frame that lit up without Central. The rules above are the answer to each. Building it replaced the draft's ten-second grace with the Player's own report, which needs no timer.

The end review of the built change, by two reviewers, found that a cross-fade beneath could leave a Pi out of planning, that a returning video could be cut or stand still, that small libraries never rested, that a covered show could leave the plan with nothing held, and that a pause outlasting the show above was not counted as cover. Each is fixed, with a test. Random sessions run with and without the rest then found three more: a line that went on from the turn a return had cut, a paced one that went on from before its rest, and videos chosen again when their report had been lost, which Central did before this change too.
