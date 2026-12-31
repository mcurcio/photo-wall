# Player execution module

Status: implemented platform-independent, stateless execution leaf. Recording-renderer tests establish semantics; native and physical evidence remain separate.

`player/executor.py` accepts authenticated current-session configuration, Plans, commits, and revocations; enforces epochs, revisions, binding generations, leases, clock health, readiness, and exact assignment identity; owns process-local cache pins; and drives the Renderer. It imports no central, media, database, queue, appliance, or persistence package.

## Authority and API

The constructor is `Executor(player_id, cache, renderer, clock, mapping, prepare_lead=5)`. It has no state path and never restores identity, plans, commitments, execution history, cache metadata, pins, or observations.

- `accept_configuration`, `accept_plan`, `accept_commit`, and `accept_revocation` accept only models delivered through the authenticated Player service. Exact duplicates are idempotent; stale or mismatched Player, epoch, Plan, revision, readiness sequence, binding, and validity are rejected.
- `resolve_cached` checks an optional surviving content-addressed file before any media request. The cache verifies its exact size and SHA-256 and then creates only a process-local pin. Missing or corrupt files remain unsecured.
- `acquire` streams bounded bytes into the disposable cache without holding the execution lock, verifies completeness, and rechecks current authority before reporting success.
- `verify_secured` checks secured files away from the render thread, every 10 seconds: a file written, replaced or removed since its bytes were last hashed is hashed again, and every file is after a decode or integrity failure and at least every `REHASH_INTERVAL` (10 minutes). Loss invalidates preparation/readiness and triggers reacquisition of the same central assignment.
- `prepare_imminent` and `tick` run on the Renderer owner thread. They do no download or file hashing. Preparation, whole-Player capacity, commitment, and successful presentation remain distinct facts. A layer already playing whose picture is being finished again (new room lights, picture settings or Position) keeps its preparation and its grant: the screen keeps the finished picture until the new one is ready, never what the layer covers.
- `readiness` returns an epoch-local increasing sequence. Every central Commit names the exact readiness sequence it authorized. `invalidate`, `cancel`, and `release` revoke the corresponding process authority and release resources.

The Executor is the sole local authority owner. Player service workers may fetch bytes and pass typed messages, while the Renderer may prepare and present immutable compositions; neither may independently select content or extend an execution lease.

## Session reconciliation

Every Player process starts empty and enrolls with fresh credentials. Central returns the current equipment configuration and a higher authority epoch. Accepting a newer epoch clears all assignments, commits, observations, retained pictures, readiness history, and process-local pins before current state is rebuilt.

Within one epoch, the Plan ID is stable and revisions increase. Configuration or binding-generation changes invalidate incompatible work. Exact secured media identity cannot change in a rolling revision. Omission from a complete newer Plan revokes execution immediately. Cancellation prevents an older in-flight download or duplicate message from resurrecting authority.

No local journal bridges a crash. A restarted process initially shows black, establishes fresh clock health, enrolls, validates any surviving cache candidates, and reacquires anything missing. Central retained assignments determine the exact content; cache loss never rerolls it.

## Timing, continuity, and presentation

Only active committed layers execute. A Commit grants one revision's layer; a newer revision that keeps the content reaches the Player before Central can commit it (that needs the Player's readiness for the newer revision), so the grant already accepted still starts the content at its time, in the order it granted, until the fresh Commit renews it. Whatever ends a Commit (revocation, lost preparation, clock health) ends the carried grant too. Preparation is limited to current and imminent work. The authenticated `/v1/player/time` mapping gates readiness and local scheduling. A stale, stepped, or uncertain mapping prevents new clock-dependent work while already authorized visible output may remain until its lease expires.

Layer start, end, media origin, fades, and ordering remain central facts. Covered video resumes at current logical position. What a Frame keeps for when nothing plays is the after-state Central planned on each layer, which the Player applies for the current process and binding ([what a Frame keeps](execution-contract.md#what-a-frame-keeps)). Cache presence or preroll alone cannot become fallback. Failed replacement preparation or presentation preserves a still-valid existing composition; expired or revoked authority falls through to an authorized retained still or black.

**Resting shows** ([0058](decisions/0058-a-covered-show-rests.md)). `Plan.resting` names the shows beneath what a Frame shows. The Executor holds each one's picture as it holds a layer's bytes, apart from the timed assignments, so nothing times, prepares or reports it as one. Every pass asks [player/stack.py](../player/stack.py) from the top down when each show plays: from the instant nothing opaque above it can. Its slots (`contracts.continuation.resting_layers`) are then prepared, drawn and reported like any other, and dropped once something above is drawn opaque and more follows. A plan sent again keeps the picture that plays; one that names the show no more takes it over.

Running-process control outages may preserve the current authorized composition. Process restart and cold boot require central connectivity and fresh authority. The Executor makes no reboot-survival promise.

Tests cover two Outputs, foreign Player rejection, secured-before-commit behavior, cache survivor validation, corruption/loss, cancellation during acquisition, imminent preparation, capacity, stale/duplicate/reordered messages, epoch rotation, clock step/staleness, current video reveal, fades, failure retention, expiry, preview expiry, and renderer resource release. These tests do not establish Pi capacity, PXE, HDMI continuity, or visible synchronization.
