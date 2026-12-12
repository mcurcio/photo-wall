# Slice D: the owning documents for the live map (frozen page; docs only)

Specialty: technical writing in the owner's plain words (AGENTS.md routing, decision records, module docs, the runbook, the roadmap).
Branch `feat/live-map`, shared checkout; edit only the files below. Starts at once from the pages; finishes after N, K and C have landed, so it says what was built (read their commits and errata). Lands last.
Read first: [decision 0039](../../../docs/decisions/0039-the-live-map.md), the pages `N.md`, `K.md`, `C.md` and `UX.md` in this folder, AGENTS.md's "Put each policy in its owning document and link to it".

## Files owned

| File | Change |
|---|---|
| `docs/decisions/0039-the-live-map.md` | an "As built" section: where the build differs from the decision, what CI proved, the bench result or NOT RUN |
| `docs/player-architecture.md` | telemetry: the Player line's `frames` now states what each Frame presents (`Presenting`), when it is put, and that it is the Player's word, not the panel's |
| `docs/execution-contract.md` | beside shown history: the observation (an event per layer, each must arrive) and the Frame report's `presenting` (the state now) are two facts; which reader reads which |
| `docs/runbook.md` | the live map: how a tile gets its picture, the changes stream (`/v1/operator/home/changes`) behind the deployment's ingress (no buffering, `X-Accel-Buffering: no`; an idle cut reconnects), what "Photo not available" means, and the bench step |
| `docs/design-language.md` | §4 "Members for the live map (3b-ii)" and the WallMap/WallTile row; §5's polled reads: Home pushed for a Frame's picture and word, read every 5 s for the rest; §8's F1 row and a Frame page header row for #106 (UX.md "Departs from DL §8 row", with C.md's departures) |
| `docs/operator-console-design.md` | setting #106: "What the Frame presents now", Frame page › header and Home tiles, default "shown, never set" |
| `docs/roadmap.md` | 3b-ii's Status line; F1's row (Today, Now); G1's "the manual Refresh remains until 3b-ii" if it is stale; the settings status for #106; the delivery table's Developed column for 3b-ii: the PR link |
| `AGENTS.md` | the code map: `contracts/` (`node_state.py` `Presenting`), `central/` (`infra/home_wakes.py`, `infra/frames_changes.py`, the changes route in `home_routes.py`), `player/` (what it states of each Frame), the console row for Home (the picture, `domain/presented-picture.tsx`, `domain/thumbnail.ts`); the "Touching X → read Y" row for Home gains 0039 |

Not yours: `docs/decisions/0036-…` and `docs/module-planner.md` (K's), any code or test.

## The PR

The draft PR is the delivery's one PR: <https://github.com/mcurcio/photo-wall/pull/PR_NUMBER> (the architect's report names it; put that link in the roadmap's Developed column).

## Acceptance and one probe each

| Criterion | Check | Probe |
|---|---|---|
| Every link resolves | `python3 scripts/check_docs.py` | break one anchor in AGENTS.md |
| Each rule has one home | read: 0039 holds the decision; the module docs link it and state only their part | duplicate 0039's "gives up" list into the runbook and see it is caught in review |
| The roadmap names the PR and #106 | read the 3b-ii row and the settings status | — |

Plain words: no "SSE", "NOTIFY", "node_states" or "KV" in the roadmap, the operator console design or the design language; the runbook and module docs may name them where an operator or developer needs them.

Commit: `docs: the live map as built (0039, the runbook, the roadmap)` with the trailer, paths named.
