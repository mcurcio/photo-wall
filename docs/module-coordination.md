# Central execution coordination

Status: accepted central implementation contract, revised for transaction-bound domain interfaces and typed outcome delivery.
Extends [decision 0003](decisions/0003-coordination-and-player-execution.md).
The central application owns this module, its PostgreSQL schema, and integration. Players hold only current session state.

`Coordinator` depends on the public `CoordinationMedia` port for authored candidates, offer pinning, grant acquisition, and expiry. It does not call media repository private methods or read/write media tables. The media implementation owns its SQL and locks. Installation/registry, Runtime, Planner, coordination, and media operations enter through named application operations with caller-bounded transactions; one domain does not reach into another domain's private storage.

`RuntimeStore` restores the pure Runtime from a single PostgreSQL snapshot; a writer does so under a
transaction advisory lock, applies one command/current-time advance, then persists
the complete snapshot and revision. A read of the Runtime (`RuntimeStore.read`: the operator's
Runtime read, a Frame's "in use" check) takes no lock: it restores one READ ONLY snapshot of what
was last committed, so it never queues behind the writers nor is refused `lock_busy`; only a
transaction that writes from what it read takes the locks (`read_locked`). Admission IDs, snapshotted Scene trees and
Program boundaries therefore survive process restart. No in-memory Runtime is an
independent authority. Future projection runs on a copy and does not persist future
activation or Actuator effects. Commands validate before committing; a failure
rolls back the whole change. Schema migration and runtime locks use distinct keys.

`Coordinator` serializes plan/readiness/commit changes under a second transaction
lock. Lock order is coordinator, runtime (when needed), current Player rows,
Output and Frame rows, then media quota/reference lock. **No read takes a lock that a writer
waits for while holding another**: the media lock (`MEDIA_LOCK`) is taken only by writers, and
every operator read of the media (`GET /v1/operator/media`, a Source's candidates, the authored
photos' check) reads one READ ONLY snapshot without it (held for every read of the media
repository and every operator read route by `tests/test_media_reads_lock_free.py`). Its takers:
the offer and lock checks, a Pi's media grant, a Scene's authored check and a Source's save, each
under Coordination; the scheduler's measurement requests (`request_measurements`); eviction, per
file; and the planning pass, which takes it at its Source activity and holds it, under
Coordination, through the Scene lines, the projection and its preparation requests until it
commits: the whole pass. Every taker on a request's path takes Coordination first, so the pass's
long hold of the media lock adds no wait to a request that its Coordination hold does not already
make; it delays only the worker's eviction. A Coordination holder that waits for the media lock
therefore waits on a write, never on a read's whole-pool work (the bench of 2026-12-13: a Save and
apply now and a Pi's request refused `lock_busy` together). Registry's enrollment,
binding, placement, calibration, profile, deletion and retirement
writes serialize through the coordinator lock; equipment writes also take Runtime's
lock before their row locks. Media grants take the coordinator lock before
authorization and refuse a drained Player. A Player's session locks its Player's row alone
(`FOR SHARE OF p`, `FOR UPDATE OF p`), never its Node's, though it reads there whether the Node is
retired (`central/infra/node_players.py`): a retirement writes the Node's row, then raises the
Player's `authority_epoch`, so the two never wait on each other in a ring and an open session ends
at its next call. No database transaction spans downloads,
decoder work or WebSocket sends. Configuration reads and offers validate current
Player epoch and Frame generation while holding the same transaction's row locks.

A fleet transaction that also needs a device takes, after Coordination and Runtime, that
device's fence (`central/fleet/device_fence.py`). The fence is a per-device reader/writer lock:
an operator action on a device (the operator's reboot among them) holds it shared (`act`), so
no request waits on another's slow COMMIT; a boot offer and retirement hold it exclusive
(`change`), and a `change` not granted within the lock timeout answers 503 `node_device_busy`
with Retry-After. A transaction holds at most one fence: taking its device again is free, an
upgrade or a second device is refused. Operator device reads take none and read one READ ONLY
snapshot. The release writer takes its own lock, alone. There is no fleet-wide lock, and no
Node lock: its only taker, the display exchange, went with the Pi's old HTTP path
([0034](decisions/0034-central-schema-consolidation.md)), as did the producer rows its posts held.

**Output losses are judged from the `display` line** ([0034](decisions/0034-central-schema-consolidation.md),
S4b part 2). The worker's Output report judge (`central/infra/display_store.py`) records each
Output report and, only when a report turns a bound Output's `connected` from true to false or
back, takes Coordination then Runtime (`acquire_runtime_locks`) before any row lock and calls
`OutputLossLedger` (`central/coordination.py`): `lost_in` writes one unresolved `output_losses`
row for the Frame bound there (cause `display_host`, `output_disconnected`) and marks invalid
every execution commit of an offer layer on that exact binding; `restored_in` resolves it when
the display is connected again. A report that changes no bound Output's connection takes no
Coordination or Runtime lock. A Player exit or a surface invalidation no longer records a loss.

**A lock that times out is a retryable refusal** (`central/lock_waits.py` `mount_lock_refusal`,
mounted once by `create_app` over the operator and node routes): any request whose transaction
hit `LockNotAvailable` answers 503 `{"error": "lock_busy"}` with `Retry-After: 1`, never a raw
500, after logging the holders of Central's own locks (Coordination, Runtime and the media lock)
and of every advisory lock someone waits for, read on a connection of its own: each with its
transaction's age on PostgreSQL's clock now (`clock_timestamp()`), what it waits for itself and
the pids it waits on (`pg_blocking_pids`), so a holder that is itself waiting names who kept the
line waiting. What an operator does with it: [runbook › Node control](runbook.md#node-control).

A row, and a projected Commit, changes only when its meaning changes. A readiness report writes
the Player's feedback row; it rewrites a grant (`execution_commits`), a group's status or the
Player's configuration only when that changed. A delivery projects one Commit per grant (group,
readiness sequence), so a grant written later never changes a Commit the Player accepted, and an
unchanged state is the same control delivery (`state_digest`), never a new one.

An idle-only equipment drain persists an affected-Output snapshot and cancels
outstanding atomic groups in the same transaction. New offers omit that Player's
Outputs; old plan delivery carries cancellation. A prepared drain may abort only
after authorization expiry plus margin, a fresh current-epoch applied control
receipt, offer/configuration revalidation and a repeated idle check. The aborted
record remains as a tombstone until a new attempt replaces it. `stop_committed`
persists across restart and deadline expiry and cannot use the prepared abort.
This foundation exposes no remote command or stop permit, does not interrupt an
active Run, and has no committed-stop reconciliation or per-Output handoff. Those
require the accepted fleet trust and Runtime policies.

The complete configuration has its own persisted monotonic revision per Player
epoch. Comparing the normalized full snapshot detects removal and changes to
either Output; taking a maximum of Frame revisions would miss independent edits.
All bindings permit calibration; only `enabled_outputs` permit execution. A cold
Player still needs a freshly rotated epoch even when the stored configuration is
unchanged. What a Frame keeps after a layer (`Layer.after_end`) is an explicit central
decision ([execution contract](execution-contract.md#what-a-frame-keeps)); it changes nothing by
default, including temporary overlays.

Short output-identification requests are operational registry state, separate
from Frame and Scene content. Central stores at most one request per Player,
with its Output, current authority epoch and fixed 15-second expiry; a new
request supersedes the prior one. On each delivery, Central includes the cue
only while the Player epoch is current and the Output remains connected and
unbound. Expired or no-longer-eligible requests are removed. The cue appears in
both the REST state and WebSocket state envelope, and its remaining duration is
computed by Central for that response. Acceptance means the request was queued;
it is not a playback observation or proof of visible output.

Offers use a stable per-epoch plan ID and increasing revisions, retaining exact
manifests until their execution lease expires, or longer while the Player may still be cycling
one: an offer at or past the revision of the Player's latest readiness with a continuation whose
`until` is open or still ahead is kept (`_cleanup`, [0032](decisions/0032-the-player-continues-centrals-plan.md)). A lease lasts to the end of the
offer's longest layer, so an offer goes sooner once it holds nothing of its own (`_drop_superseded`): the
Player's latest readiness names a later revision, the offer's own preparation horizon has passed, and every
layer it has still to end is in a later kept offer, up to the acknowledged one. At most 64 outstanding offers are
allowed per Player epoch; missing acknowledgment produces backpressure, logged as a warning, and degraded
health. What planning, settle, a delivery and a readiness report read of the stored offers goes through `PlanOffers`
(`central/infra/plan_offer_store.py`): the table says which offers there are and at which row version,
and the process reads and parses each version's manifest once, since an offer never changes. Horizon
renewal is quantized to 30 seconds while retaining at least the
configured 300-second preparation horizon. A manifest change may produce an
earlier revision. Neither an acknowledgment timeout nor changed live membership
permits rerolling possibly secured bytes: all unexpired offers and confirmed locks
are conservative Planner locks under their current binding authority, including
those recorded before a same-key Player epoch rotation. A matching enabled
Frame/Output/generation keeps that exact content identity. Historical offers
only constrain content: fresh plan revisions, offer budgets, readiness and
commitments remain current-epoch scoped. Retired Players, disabled Outputs,
stale bindings and expired content do not regain authority. Conflicting live
content records fail closed with `inconsistent_content_lock`. Old offers in
the current epoch can accept delayed byte-security feedback but never authorize playback of an
obsolete revision. An explicit release acknowledgment may later optimize this
conservative expiry policy; it is not assumed from silence.

The coordinator builds required groups from Runtime intents, including intents
whose media/Frame is unavailable. All Frame contributions sharing a root and exact
cycle start are required in that cue; omitted targets are absent. A group identity
also includes its binding/Player epoch cohort so replacement/rejoin is explicit.
Only a layer that awaits a grant (a Run's first turn, `Layer.awaits_grant`) belongs to a group
([0032](decisions/0032-the-player-continues-centrals-plan.md)); every later turn and every continuation slot starts at its
instant on the Player with no Commit. Normal due work commits only within the 5-second
preparation lead, on the Player's latest capacity/prepared feedback for every required
assignment: neither the report's age by Central's receipt nor the Player's clock bound refuses a
grant (`CoordinationLimits.readiness_seconds` is gone); freshness is the readiness sequence the
Commit echoes, which the Player checks. First reconciliation of an already-active cue receives a
5-second late-join preparation deadline and retains its original media origin.
Recording Actuator effects
remain current-state operations owned by Runtime and are never projected effects.

### Wall actions under the Coordination lock

Skip, Previous, Pause, Carry on and Never show ([0036, as built: slice 3](decisions/0036-home-frame-status-and-wall-actions.md#as-built-slice-3)) are facts recorded by `central/infra/wall_action_store.py` `PgWallActions` (tables `frame_skips`, `frame_pauses`, `never_show`, migration 141), each command one transaction holding `COORDINATION_LOCK`: the Frame's facts now (`frames_now_in`: the layer on screen in its Player's newest valid offer, its photo, secured, dark, continuing, its pause, Previous's photo), judged by `central/wall_actions/policy.py` `refusal`, recorded with its audit fields, then `notify_if_written_in`, so the commit wakes the scheduler. A repeated `request_id` answers the first record with `duplicate=True`. The planning step reads `actions_in(conn, now)` under the same lock and passes it to `project(actions=...)`; no other path reaches a Player. Never show and Show again each write one `events` row (`never-show`, `show-again`). The skips and pauses that ended over a day ago (`ACTIONS_KEPT_SECONDS`) are dropped by `WallActionRetention`, the scheduler's `wall-action-retention` step (every `RETENTION_EVERY`, off the tick), in whole bounded batches through `central/infra/batched_retention.py`.

### Continuations, reservations and continuation observations

Decision [0032](decisions/0032-the-player-continues-centrals-plan.md) (the Player keeps cycling Central's plan while Central is slow or
down). Before projecting, `_plan()` reads each Player's latest readiness in its current epoch and
hands the Planner what that Player may draw without Central: every listed photo of every stored
offer at or past that readiness's revision (`central/wall_plan/continuation.py`
`held_reservations`), and each photo the Player reports carrying (`Readiness.carried`), each
reserved on its Frame so the wall plan never gives it to another Frame meanwhile; and each Frame's
reported show-clock bound, which sets that Frame's hand-over guard. Each proposal's continuations
travel on the offered Plan, and a change to them alone is a new revision, except one of spares
([0056](decisions/0056-spare-photos.md)) that leaves the offered ones allowed and as many
(`_continues_alike`). What each Frame showed last, from which spares come, is read only for Players
that offered `spare_photos` (`_spare_source_in`).

An observation naming no layer of its plan is a continuation slot when
`contracts.continuation.continuation_source` finds the continuation, slot and source layer that
generated it at its observed time (`_observed_layer`). `_observe` records the event under the
slot's own id with `continuation_source` in its detail and the shown history against the source
assignment; `_presented_from_an_earlier_offer` does the same for a `presented` slot of an earlier
offer (a Frame rejoining after an outage reports under the revision it held), and the report is
still answered stale. A slot of a spare is recorded alike, but writes no shown history: a spare is no
selection of this plan. Neither found: `stale_binding` (403) as for any unknown id.

A resting show ([0058](decisions/0058-a-covered-show-rests.md)) follows the same rules: its picture and spares are reserved from the offer on, other spares alone make no new revision (`_rests_alike`), and its picture is pinned and served while an offer names it. A Player reports that picture secured like a layer's, and it is never locked: no showing exists yet. What a Player shows of it by itself is reported under a `rest-` id, which `contracts.continuation.resting_slot` resolves. That one is shown history (`record_uncovered_in`), though no selection of Central's names it, and so is a spare it shows then (the one exception to 0056's rule that a spare writes none: here Central goes on with that photo): the next pass reads there that nothing covers the Run, and lays the same picture from the same instant.

### Cue start and late join

Each cue has two phases ([`central/cue_start.py`](../central/cue_start.py), pure; [0031](decisions/0031-show-clock-and-late-join.md)). Before its deadline (a normal cue's deadline is its start; a cue first seen late gets the 5-second late-join deadline above) the cue starts whole: `_commit_due` commits it only when every member is ready, so exact multi-Frame starts stand wherever they can be kept. From the deadline to the cue's end each member is committed alone as soon as its own Player reports it ready, with the ordinary Commit (committed at now, media position now minus the media origin, accepted by the Player's gate). Nothing waits for a timer: `readiness()` already runs `_commit_due` on each report. A multi-Frame cue with a laggard starts without it, and the laggard's start is not exact, only its position. Only the grant is whole: a member that loses readiness after the Commit and before the start loses its own grant, the others keep theirs and start on time, and it joins alone when ready again.

A skip means only that the cue was superseded (`superseded`). A cue is no longer skipped for a missed start (`not_ready`), a lost readiness or a membership change (`cue_membership_changed`): a started cue that would grow takes the new member in and what it granted stands, and a Player's lost readiness is that member's own, re-granted when it reports ready again. A skipped cue that comes back on the timeline gets a fresh cohort on every branch, because `_groups` tests a skipped latest cohort first, before any membership comparison, so a skip is never terminal. Central's freshness of a Player's report is the readiness sequence the Player echoes, never its age by Central's receipt nor the Player's own clock ([0032](decisions/0032-the-player-continues-centrals-plan.md)).

Readiness sequence numbers increase across an epoch. A secured receipt checks the
retained offered manifest and creates an immutable byte lock before commitment.
Failures invalidate prepared state and commitments; the failure codes stay in the
Player's readiness, held in its show state, and feed acquisition cooldown/replanning. Already executed output
cannot be retroactively revoked; Players independently reject invalid readiness
and use compatible fallback. Observations are evidence, not execution authority.

A Player's show state is one row, `player_show_state` (decision 0034), written only
by Coordination: its last configuration, its readiness, and the
mark of its observations. A Player numbers its observations once per
change, in order, within its epoch; one at or below the mark is a repeat (Central
took it, then its answer was lost), answered and not written. A "presented"
observation is shown history (`shown_photos`); Central keeps no other log of them.
Runtime preserves logical lifecycle semantics when a physical execution fails: an
observation never finishes or cancels a Run. A skipped group's revocation number
comes from the sequence `coordination_skip_sequence`, so it always rises.

Media references are inserted in the offer transaction before it becomes visible.
The gateway rechecks epoch, binding and unexpired exact grants for every request,
then acquires a transfer reference before opening a canonical nonsymlink file.
Ready blobs cannot be offered while deleting or corrupt. The media repository's
quota/ref lock is shared by offers, publication and GC; no source URL enters this
module's Player payloads. Filesystem publication remains a separate journaled
operation in [the media module](module-media.md).

Required checks: real PostgreSQL concurrent duplicate admission; restart preserves
Run identity; full configuration revisions; atomic offers/content locks; late and
reordered readiness; epoch/rebinding races; complete required-group readiness;
deadline skip and current-position rejoin; lease-safe old offer protection and
bounded backpressure. These checks do not establish hardware timing or rendering.
