# Slice K: a skipped photo is held off its Frame's next turn (frozen page)

Specialty: the Planner (Python, pure planning over repositories). Small slice; a bug from the 3b-i bench.
Branch `feat/live-map`, shared checkout; edit only the files below. Starts at once, beside N, C and D; shares no file with them.
Read first: 0036 [As built: slice 3](../../../docs/decisions/0036-home-frame-status-and-wall-actions.md#as-built-slice-3) (Skip's cut, `cut_anchor`, the reservation), `docs/module-planner.md` (the wall plan, the Scene's line and its tiers), `central/wall_plan/order.py`'s docstring (tiers, passes), and the errata's E-HA-F3 section (the last Planner fix, `_take_again`).

## What the bench saw

After Skip 2 skipped photo X4 (itself Skip 1's replacement), the very next slot on that Frame showed X4 again 28 s later, while X1 and X3 had waited longer (pool of 4, shuffle).

## What the architect found (to confirm with the reproduction first)

- 0036 holds a skipped photo off **every other Frame** until the slot that replaced it ends (`_apply_skips`' `Reservation`), and avoids it **in that replacing slot** (`_Successor.avoid`). Nothing holds it off **the same Frame's next turn**. 0036 does not say it does; the bench shows it should: Skip means "not this photo now".
- Likely cause: the Planner offers every slot starting within `horizon_seconds` (300 s) as a layer, and an offered layer is a lock whose photo is kept. With 28 s turns, the turn after Skip 2's successor was already offered, holding X4 (a pool of 4 cycles a photo every few turns, and a successor's line pick may take a photo that a later lock on the same Frame also holds). `_apply_skips` sets aside only the showings overlapping the successor's span, so that lock stood. A pass roll can do the same where nothing is locked: in a new pass every photo shown within `no_repeat_days` is tier 1 and ordered by the new shuffle, so the skipped photo can rank first.

## The rule (an engineering choice; record it in 0036 as built)

**A skipped photo is avoided on its Frame from the press until the end of the turn that follows its successor.** The successor already avoids it. The next turn of the same Run on that Frame (`_Frames.next_turn` of the successor's intent) also gets it in its slot's `avoid`; when that turn was already offered holding the skipped photo and has not started, its lock is withdrawn and the turn is re-planned under a successor id (`successor_id(next_turn_assignment_id, str(skip.skip_id))`), as Never show withdraws an unstarted lock. A lock of another photo is kept. A hand-placed turn (an authored contribution) keeps its photo (it is secured; 0036). A Frame never goes blank for it: when nothing else fits and is free, the slot follows the existing fallback (`_take_again`, keep the previous photo), never the empty Frame. Later turns follow the line's tiers as today.

## Files owned

| File | Change |
|---|---|
| `central/planner.py` | `_apply_skips`: the next turn's avoid and, where it holds the skipped photo unstarted, its lock withdrawn and re-identified (`_Applied.aside`, `_Applied.renamed`, a `_Successor` with `avoid`) |
| `central/wall_plan/assignment.py` | only if the slot's `avoid` must reach a path that ignores it today (state it in the commit) |
| `tests/test_planner_wall_actions.py`, `tests/test_skip_never_show.py` | additions |
| `docs/decisions/0036-home-frame-status-and-wall-actions.md` | As built: slice 3's Skip row and "What it gives up": the next turn's avoid, with the bench case |
| `docs/module-planner.md` | the Skip rule where it states Skip's avoid |
| `.claude/errata.md` | your own dated section: the cause the reproduction showed |

## New signatures

None public. `_apply_skips(applied, frames, skips, locks, now, guard)` keeps its signature; any helper you add is private to `central/planner.py`.

## Acceptance tests and one mutation probe each

| Criterion | Test | Mutation probe |
|---|---|---|
| The bench case: two skips, pool of 4, shuffle, 28 s turns, the next turn already offered holding the second skip's photo: the turn after the second successor shows another photo | `tests/test_planner_wall_actions.py::test_a_skipped_photo_is_not_the_frames_next_turn` (pure `project`, a controllable clock, the offered plan as locks) | drop the next turn's avoid |
| Its lock is withdrawn, under a new id stable across passes, only when it holds the skipped photo and has not started | `tests/test_planner_wall_actions.py::test_the_next_turns_lock_is_withdrawn_only_for_the_skipped_photo` | withdraw the next turn's lock whatever it holds |
| One photo in the pool: the Frame is never blank | `tests/test_planner_wall_actions.py::test_a_one_photo_scene_keeps_showing_after_a_skip` | make the next turn's `avoid` refuse the fallback too |
| Through Coordination, end to end | `tests/test_skip_never_show.py::test_skip_holds_the_photo_off_the_frames_next_turn` (DB, real Coordinator pass, two skips) | keep the next turn's lock |

If the reproduction shows another cause, fix that cause with the same tests and say so in errata. If it shows nothing wrong (the next turn never held the photo), record why in errata, keep the reproduction test, and stop there.

## Checks

ruff, lint-imports ("The wall plan is pure", "Wall actions are pure"), check_docs; the unit tests above; the DB tier for `tests/test_skip_never_show.py tests/test_planner*.py tests/test_coordination*.py`. No contract or console change.

Commit: `fix(planner): a skipped photo is held off its Frame's next turn too` with the trailer, paths named.
