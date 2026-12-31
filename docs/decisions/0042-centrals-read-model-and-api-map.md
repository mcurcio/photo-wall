<!-- page-kind: decision -->
# 0042 — Central's read model and API map: Node state from the bus, views pushed

**Date:** 2026-12-17 · **Page kind:** decision · **Status:** accepted by the owner, 2026-12-17; [step 1](#as-built-step-1) and [step 2](#as-built-step-2) built, steps 3 to 6 not built. **Layer:** system (where Central keeps what the Nodes state, how the console learns of a change, and which transport carries which kind of traffic). **Builds on:** [0017](0017-node-redesign-r3.md) C13 and C20 (the worker records each Node's bus), [0033](0033-central-write-load.md) (Central's write load), [0034](0034-central-schema-consolidation.md) (`node_states`, migration 119), [0037](0037-each-layer-states-itself.md) and [0038](0038-the-node-api-and-what-each-view-shows.md) (each layer states itself; Central consumes), [0039](0039-the-live-map.md) (Home's changes stream).

**Decision owner:** the owner. His words are quoted; everything else here is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "My deployed photo-wall instance is making almost 500 database queries per minute, even though my installation is pretty quiet at the moment." | owner, 2026-12-15, chat | finding | measured in [0033's amendment](0033-central-write-load.md#amended-2026-12-15-the-quiet-installs-statement-count) |
| "i'd argue that this is the wrong design altogether. First off, the nodes are the source of truth and should emit their data via NATS (on change at a minimum, potentially also via occasional cron-like pushes). Thus, Central should have easy access to the data without going to the database at all. The data could be pulled from the nodes directly, or from a Central cache. It almost begs the question of whether we need the node data replicated to the Central database at all...?" | owner, 2026-12-16, chat, on the console's 5 s poll | guidance | this record |
| "i want the proposal to map out an API -- what is on NATS/websocket, what is on graphql/REST?" | owner, 2026-12-16, chat | guidance | [the API map](#the-api-map) |
| "Approved" | owner, 2026-12-17, chat, to the seven questions below, each with its recommendation | decision | every recommendation taken |
| "Each Pi directly, as written" | owner, 2026-12-17, decision card, to "Where should the web process read each Pi's state from?" (the other option: the worker puts each value it drains into a bucket on the hub, which the web process watches) | decision | [step 1](#as-built-step-1): the web process reads each Pi itself |
| "the goal is for NATS to become *the API*" | owner, 2026-10-16, [#106](https://github.com/mcurcio/photo-wall/pull/106) | guidance | reads move onto NATS |
| "Only what Home Assistant uses moves onto NATS; the console stays on HTTP" | owner, 2026-10-16, Q3 A ([central_api.py](../../contracts/central_api.py)) | decision, revised here | revised for the console's reads only; its writes stay on HTTP |

## The problem

A quiet install with one Pi made about 500 statements a minute; [#175](https://github.com/mcurcio/photo-wall/pull/175) cut the steady part from about 565 to about 340. What is left is structural. One open console tab reads the snapshot (about 18 statements) and Home (about 20) every 5 s, about 450 a minute on an empty database, and costs the most when nothing changes: a 304 still reads every input to compute its ETag. A change lands 0 to 5 s late. And a Node's state takes a detour: the Node states it on its bus, the worker writes it to `node_states`, and the web process reads it back and joins it on every request, although the Node's bus holds the value and Central drops its copy whenever that bus starts anew ([0038](0038-the-node-api-and-what-each-view-shows.md)).

## Decision

The owner's seven answers, 2026-12-17:

1. **Node level state leaves Postgres.** `node_states` is dropped. Events, gaps, stream cursors and a Node's last-heard time stay (`events`, `node_links`): the worker still drains every stream for history.
2. **The web process holds the read model.** It becomes a client of its own hub and watches each enrolled Node's state keys (a KV watch: the current value, then each change). It also caches authored state, reloaded per table on the commit's NOTIFY (the `CommitWakes` channels), with Postgres written first and still the truth. Views (Home, Hardware, each Frame and Node page, the snapshot's parts) are pure functions of the mirror, the cache and the clock, recomputed when an input changes or a time they depend on passes, and published with a version when the result differs.
3. **The console is pushed its views.** Built first on Central's own WebSocket carrying the view documents; then moved to NATS over WebSocket through Central's origin, as Galleria reads Central's keys today, with a short-lived read-only NATS user minted from the operator's session. The view documents are the same on both, so the move changes no page. Writes stay on REST.
4. **No GraphQL.** One first-party client, views already shaped per page on the server, reads moving to a push: GraphQL would add a third push channel, and resolvers that join on request would bring back the per-request reads this record removes. Worth another look only if outside clients want reads no view serves.
5. **No periodic pushes from the Nodes.** A KV watch gives a late reader the current value, and a Node's connection to the hub says whether it is reached.
6. **The Player's own HTTP traffic** (time every second, hello, readiness, observations, control acks, the plan on the session socket) moves to the bus in a separate record, **after** the console work.
7. **A Node unreachable across Central's restart shows less.** With no copy, its page has its `node_links` row (name, last heard, address) and Can't tell for its layers, not its last statements. Accepted.

### Ownership

| Fact | Owner and truth | Postgres |
|---|---|---|
| Each Node layer's present state (Node, Player, ports, Displays, Frame reports, impeded, room lights drawn, light readings) | the Node, on its bus | not kept |
| A Node's events and gaps someone reads later | the Node states them; Central keeps the history | `events`, as today |
| Stream cursors, a Node's last heard | Central's link | `node_links`, as today |
| Authored state (Frames, bindings, Scenes, Sources, programs, power, House, room-light setup, Never show, paper profiles), plans, the library, releases, enrolment, sessions | Central | kept: the only copy |
| A Frame's word now | derived by Central | not kept as current state: computed in memory |
| A Frame's word history | Central | the week of `frame-status` transitions in `events` |
| A Player's liveness | Central, from the session socket, until question 6's record | kept |

Rule for anything new: Postgres holds what Central owns or what someone reads after the fact. A value that describes the present and has an owner elsewhere is read from that owner.

### Start, restart and consistency

On start the web process loads authored state, subscribes to each Node, and serves once every reachable Node has answered or a short bound passes; until then a Node reads Can't tell, as before its first read today. A Node bus that starts anew sends its values in a new epoch and the mirror drops the old epoch's, 0038's rule. Each view is computed from one moment of the mirror and the cache, so two facts on one view never disagree. A REST write answers after its commit; the view it changes follows on the push. One house is a handful of Nodes and tens of Frames: the model is well under a megabyte, and a second replica would build its own copy the same way.

## The API map

The transport follows the kind of traffic, not the consumer.

| Kind of traffic | Transport | Why |
|---|---|---|
| Level state (what is true now) | NATS KV: one key per fact, put on change; readers watch | the owner publishes once; every reader gets the current value on subscribe and each change after |
| Events (what happened; each must arrive) | NATS stream on the owner's line | ordered, replayable from a cursor |
| Asks to a component (Reboot, Restart Player, Install) | NATS request and reply, `<component>.method.<name>` | the component that acts answers |
| A person's commands and authored-state edits | REST | validation, a transaction, a status code, idempotency, the operator in the audit row |
| Bytes (thumbnails, media, LUTs, boot artifacts) | HTTP GET | caching, ranges, the browser's own image loading |
| Sign-in, enrolment, health probes | HTTP | OIDC and Kubernetes speak HTTP |

| Consumer | Reads (NATS) | Asks (NATS methods) | Writes (REST) | Bytes (HTTP) |
|---|---|---|---|---|
| Node components (host, apps, display, Player) | Central's keys meant for it: WALL today, its plan after question 6 | answers Reboot, Restart Player, Install | none | boot artifacts, media, LUTs |
| Central's worker | every Node line's streams, for history | sends the operator's asks | none | none |
| Central's web process | every Node's state keys, into the read model | none | serves them | serves them |
| Console | Central's views: `view.home`, `view.hardware`, `view.frame.<id>`, `view.node.<serial>`, … | none: asks go through REST, so the operator is checked and audited | every edit and command (the operator routes, minus their GETs) | thumbnails, media |
| Galleria (Home Assistant) | Central's keys and each Node's own keys, as today | `installPlayer` | none | none |
| Scripts | the same keys, with a read-only NATS user | the same methods, where allowed | the same routes | the same |

The console's view keys live beside Home Assistant's in Central's hub account: one publication path, one contract set in `contracts/`, generated for the console and Galleria alike.

## What it gives up

- **SQL over a Node's present state.** It is read on the bus (a read-only `nats` user for scripts) or in the console.
- **A web process that is a plain HTTP server.** It holds a hub connection and in-memory state; a restart rebuilds them in seconds.
- **Views computed eagerly.** A view nobody reads is still recomputed on change; at one house's size that costs less than one poll.
- **The Frame's current word as a row.** It is computed; only its transitions are logged.
- **A Node's last statements across Central's restart** while the Node is unreachable (question 7).

## Steps

Each its own pull request, shippable alone; steps 1 to 3 change no API.

| Step | Changes | Proven by |
|---|---|---|
| 1. Node mirror | The web process watches every Node's state keys and serves `node_link_latest`'s readers from memory; the worker still writes `node_states`. | every reader gets the same answer from both, on the two-Players topology |
| 2. Drop `node_states` | The worker stops writing it; a migration drops it. | the statement count with one Player drawing photos |
| 3. Authored-state cache and views in memory | Home, Hardware, Frame and Node pages computed in memory; a Frame's word computed, its transitions logged; the GETs answer from memory. | the route and browser tests unchanged; an idle console tab costs no statements |
| 4. Push | Views published with a version on Central's WebSocket; the 5 s and 15 s polls go. | the browser tests step on events, not the poll clock |
| 5. The console on NATS | Auth callout minting a read-only browser user from the operator's session; the console reads view keys through the door. | a signed-out tab is refused; a signed-in one reads only view keys |
| 6. The Player's traffic | Its own record (question 6). | that record |

## As built: step 1

The web process reads each Pi itself, as the owner chose. The worker is unchanged and still writes `node_states`.

- **The reader.** `nodeapi/hub.py` `NodeWatch` and `run_node_watch`: one client per enrolled Node, as Central's user in the Node's hub account (the user the worker's links connect as, so the hub's configuration is unchanged). The hub refuses Central a push consumer across the leaf, so each state stream of both pipes is read by the link's own pull reader (`CursorReader`, `StartAt.LAST_PER_SUBJECT`): each subject's newest value, then every change. It records nothing and keeps no cursor across a connection. Two readers per Pi now cross the leaf, the worker's and this one.
- **The copy.** `central/infra/node_state_mirror.py` `NodeStateMirror`, with the link store's rules: one value per key, replaced only by a higher sequence in the same epoch; a new epoch or a stream the bus no longer holds drops its values; a removed key reads as removed. Its times are the wall clock's when a value arrived, which is the database's as deployed.
- **Who is watched.** `central/fleet/node_watches.py` `NodeWatches` follows the enrolled set (`enrolled_serials_in`) at start, at each enrolment or retirement, at a Node's first boot offer and at least every `HUB_LOOK_SECONDS`. The first boot offer is a new wake: `claim_new_device` notifies when a Node with a serial joins (`central/fleet/device_fence.py`), on the channel every equipment change has since 2026-12-31 (`photo_wall_equipment`, `central/infra/equipment_wakes.py`), so a new Pi's watch starts at once.
- **Who reads it.** Every reader of `central/infra/node_link_latest.py` takes its values from the mirror inside the web process's own work (its lifespan, the scheduler it starts, each request and socket), set by `read_from` on a context variable; the enrolled devices and their Players are still read in the caller's transaction. Anything else (the worker, a web process with no hub, a test) reads `node_states`. The worker's readers move with step 2.
- **Wakes.** A value the mirror hears wakes the scheduler and Home by the worker's own rules (`StatementWakes.changed`, `PresentingWakes.changed`), so a Frame's word never waits for the worker's NOTIFY to race this copy. The worker's NOTIFYs stay.
- **Setting.** The web process watches only with `PHOTO_WALL_HUB_URL` set, the worker's own setting; without it nothing changes. The deployment sets it for the web container in mcurcio/iac.

| What is held | Test |
|---|---|
| Every reader gets the same values from the mirror as from `node_states`: first values and a change, a removed key, a bus killed and started empty, a retired Node | `tests/integration/test_central_node_state_mirror.py` |
| The mirror's rules: sequence, epoch, a stream gone, removed, `heard` after storing | `tests/test_node_state_mirror.py` |
| Every end-to-end Central test runs the web process on the mirror (`CentralOrigin` passes the hub's client URL) | `tests/integration/test_central_*.py` |

**Not proven:** the bench. Nobody has watched a Pi from a deployed web process yet. The statement count does not fall at this step: the web process still reads who is enrolled per read, and the worker still writes `node_states`. Step 2 removes the writes.

## As built: step 2

`node_states` is gone (migration 142). Each process that reads what a Node states watches every Node itself and keeps its own copy; nothing of a Node's present state is in PostgreSQL.

- **The worker watches too.** `central/node_bus_wiring.py` `NodeBus` runs its own `NodeWatches` into its own `NodeStateMirror` (`NodeBus.mirror`), beside its links, on the same wakes as the web process's (`photo_wall_equipment`; until 2026-12-31 `photo_wall_player_state` too, so every plan and readiness report looked up the enrolled set again). The worker's work reads from it: the bus task sets it itself, and `media/worker.py` `_run_workers` sets it for the job runtime (a reboot's or an install's `heard_node_in`, the release catalog, calibration's documents, a missed light reading). Three readers per Pi cross the leaf now: the worker's links, the worker's watch, the web process's watch. The owner chose this on 2026-12-18 ("Worker watches each Pi too") over running the judges off the watch or having the worker's jobs ask the web process.
- **The link stores no state value.** `central/infra/node_link_store.py` still drains every state stream, for its judges, and keeps the stream's cursor in `node_links`. A judge is handed only the Reads past the cursor the commit replaced, read and set in one statement that locks the row, so a batch drained twice (two workers overlapping) is judged once, as when the `node_states` upsert decided it. `reached` no longer drops values: each copy drops a stream's values when its epoch changes or the stream goes (decision 0038), and tells its `heard` callbacks with no Reads, which wake the web process's scheduler and Home.
- **The readers.** `central/infra/node_link_latest.py` reads only a copy: the one its context set, or the process's default, which nothing watches into (a process with no hub has heard no Node). The enrolled devices are still read in the caller's transaction, one statement per read.
- **Tests.** A test states values into the default copy (`tests/support/node_statements.py` `stated`, `says`, `link_commits`, `link_reached`), fresh for each test (`tests/conftest.py`); a test that watches a link itself keeps what it drained with `tests/support/heard_states.py`.

| What is held | Test |
|---|---|
| A process's watch answers as the worker's links drain the Node: first values, a change, a removed key, a bus killed and started empty, a retired Node | `tests/integration/test_central_node_state_mirror.py` |
| A state Read is judged once past the cursor, an older replay or a batch drained again never; nothing is stored | `tests/test_events.py` |
| A dropped stream reaches the copy's callbacks with no Reads | `tests/test_node_state_mirror.py` |
| The table set Central runs on: 128's but `node_states` | `tests/test_migration_128.py` |
| The worker's job, bus and House › Lights reads run on the worker's own copy | `tests/integration/test_central_install_tracer.py`, `test_central_worker_hub.py`, `test_central_room_light_tracer.py` |

**Not proven:** the bench, and the statement count with one Player drawing photos, which is this step's own proof in [Steps](#steps).
