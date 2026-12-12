# Slice N: the Node states what it presents, Central serves it on Home with an event (frozen page; the tracer)

Specialty: the Player (GLib, executor, its bus line) and Central's read side (FastAPI, PostgreSQL NOTIFY, pure policy over repositories). Python only.
Branch `feat/live-map`, shared checkout; edit only the files below. Starts at once, beside K, C and D. C's browser test waits for this slice to land.
Read first: [decision 0039](../../../docs/decisions/0039-the-live-map.md) (the rules; this page does not restate them), 0036 [Home's read](../../../docs/decisions/0036-home-frame-status-and-wall-actions.md#homes-read) and [As built: slice 3](../../../docs/decisions/0036-home-frame-status-and-wall-actions.md#as-built-slice-3), 0038 [as built, the last part](../../../docs/decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-the-last-part), `docs/player-architecture.md` (telemetry), `docs/execution-contract.md` (shown history, control channel).

## Committed interfaces (do not change them; an erratum if you must)

- `contracts/node_state.py`: `Presenting` (assignment_id, asset_id, since, window, aspect; its window validator), `FrameReport.presenting` and its rule (`presenting` set only while `showing`), `PLAYER_SCHEMA_MAJOR = 3`, `FRAME_REPORTS_BYTES = 16 KiB`. Galleria's copy is regenerated (`custom_components/galleria/contract.py`).
- `central/frame_status/views.py`: `FramePlace.presenting: Presenting | None`, and `FramePhoto.presented`'s new meaning (the served `presenting` names this layer).
- `central/home_routes.py`: `HOME_CHANGES`, `HOME_CHANGE_EVENT`, `HomeWakes`.
- `central/library_routes.py`: `LIBRARY_THUMBNAIL` (the route's path, unchanged).
- `central/console_contract.py` constants `HOME_CHANGES_PATH`, `HOME_CHANGE_EVENT`, `LIBRARY_THUMBNAIL_PATH`; `central/console/src/generated/contract.ts` is regenerated and frozen for C. Do not regenerate it unless an erratum changes a model.

No migration: nothing is stored that is not stored today (decision 0039, item 2). Reserve none.

## Files owned

| File | Change |
|---|---|
| `player/executor.py` | `Executor.presented(binding)`; tick's one writer `_note_presented(now)` beside `_note_continuing` |
| `player/rendering.py`, `player/plane_renderer.py` | `drawn_aspect(output_id)` on the renderer protocol and every renderer (the protocol's two doubles in `rendering.py` included) |
| `player/service.py` | `frame_reports()` fills `presenting` |
| `central/infra/home_wakes.py` | new: `HOME_CHANNEL`, `notify_home_in`, `PresentingWakes` |
| `central/infra/frames_changes.py` | new: `FramesChanges`, the per-Node "says something else" memory both judges share |
| `central/infra/node_statement_wakes.py` | `StatementWakes` uses `FramesChanges` (its `_frames` memory and `_changed` go); behaviour unchanged |
| `central/node_bus_wiring.py` | `record_judges`: the Player line's state stream also gets `PresentingWakes()` |
| `central/frame_status/ports.py`, `central/frame_status/policy.py` | `Picture.presenting`; `live_photo`, `presented` |
| `central/infra/frame_status_store.py` | fills `Picture.presenting`, `FramePlace.presenting` (`live_photo`) and `FramePhoto.presented` (`presented`); `PgFrameStatus.record` notifies Home when it keeps a change |
| `central/infra/wall_action_store.py` | `presented_in` is deleted (its one reader moves to the statement) |
| `central/home_routes.py` | `mount_home_routes(..., wakes: HomeWakes)` and the changes route |
| `central/app.py` | `home_wakes = CommitWakes((HOME_CHANNEL,), "photo-wall-home")`, listened always; passed to `mount_home_routes` |
| `central/db.py` | `PoolName` gains `"photo-wall-home"` (LISTEN, central/app.py: Home's changes) |
| `tests/browser/home_house.py` | `photo_on(..., presented=True)` also states the Frame presenting that layer; new `presents(...)` for C |
| `tests/test_node_state_presenting.py`, `tests/test_home_wakes.py`, `tests/integration/test_node_bus_presenting.py` | new |
| `tests/test_executor.py`, `tests/test_player_service.py`, `tests/test_node_statement_wakes.py`, `tests/test_frame_status_policy.py`, `tests/test_frame_status_store.py`, `tests/test_home_routes.py`, `tests/test_records_by_node.py` | additions (the last only if its list of Player-state readers needs `home_wakes.py`) |

## New signatures

```python
# player/rendering.py (the Renderer protocol; every renderer implements it)
def drawn_aspect(self, output_id: str) -> float | None:
    """The Frame's shape (width over height) `output_id`'s last presented commit was drawn at: its
    Placement's `aspect` (player/plane_renderer.py `_Setting.placement`); None before one, and
    after a candidate's ground, as `drawn_grant`."""
```

```python
# player/executor.py
@dataclass(frozen=True, slots=True)
class PresentedLayer:
    """The layer the Player presents on a Frame now, and since when (show time) it has been that one."""
    layer: Layer
    since: float

class Executor:
    def presented(self, binding: OutputBinding) -> PresentedLayer | None:
        """Of the composition `binding`'s Output last acknowledged drawing, when it is this binding's
        (Frame and generation, as `showing` judges) and not a fallback: the topmost layer of
        `visible_now(current.layers)` whose `layer.variant` is not None (a held, superseded layer
        included: it is what is drawn), with the show time it became the one presented there
        (`_note_presented`). None: no such layer, another binding's, or nothing acknowledged."""

    def _note_presented(self, now: float) -> None:
        """Tick's one writer of `_presented: dict[output_id, tuple[assignment_id, since]]`: an Output
        whose presented layer (as `presented` picks it) is the one kept keeps its `since`; another
        layer takes `now`; none, or an Output no longer current, is dropped."""
```

```python
# player/service.py, PlayerService.frame_reports: each FrameReport gains
presenting=None if (shown := executor.presented(binding)) is None or (aspect := self.renderer.drawn_aspect(binding.output_id)) is None
    else Presenting(assignment_id=shown.layer.assignment_id, asset_id=shown.layer.variant.asset_id, since=shown.since,
                    window=crop_window(shown.layer.crop or CENTRED, shown.layer.variant.width,
                                       shown.layer.variant.height, aspect),
                    aspect=aspect)
# (shape, not code to paste: build it however reads best; the window is contracts/photo_crop.py
# `crop_window`, the one rule player/planes.py draws by.) A report that the contract refuses is
# left out as today; `_report_on_line` already puts `frames` only when it changes.
```

```python
# central/infra/frames_changes.py
class FramesChanges:
    """What each Node's newest `frames` value says through one projection, kept only to stay quiet
    about a value that says the same: none kept means changed, and so does the kept value judged
    again under its own token (its commit was rolled back with its NOTIFY). A removed key or a value
    that does not decode is a change. Not thread-safe: one per judge, as the link store calls it."""

    def __init__(self, said: Callable[[FrameReports], Hashable]) -> None: ...

    def changed(self, device_id: str, item: Read) -> bool:
        """Whether `item` (a `frames` Read of `device_id`) says something else than the last one."""
```

```python
# central/infra/home_wakes.py
HOME_CHANNEL: Final = "photo_wall_home"     # payload: empty

def notify_home_in(conn: Any) -> None:
    """Tell every listener of Home's changes, when the caller's transaction commits, that Home's
    document may have changed (decision 0039)."""

class PresentingWakes:
    """RecordJudge (central/infra/node_link_store.py) for the Player line's state stream: one
    `notify_home_in` in the commit that stored a `frames` value whose presented layers differ from
    the last one's, by `FramesChanges` over (frame_id, generation, output_id,
    presenting.assignment_id or None) per Frame. A change of the light, or of anything else in the
    report, wakes nobody."""

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None: ...
```

```python
# central/frame_status/ports.py
@dataclass(frozen=True, slots=True)
class Picture:
    showing: bool
    continuing_since: float | None
    presenting: Presenting | None = None    # contracts/node_state.py, as the Player stated it
```

```python
# central/frame_status/policy.py
def live_photo(facts: FrameFacts) -> Presenting | None:
    """What Home's live map shows on a Frame (decision 0039): its Player's `presenting` while the
    Frame shows by contracts/layers.py `frame_showing` (the same arguments `_is_showing` passes);
    None otherwise, so an unreached Node, a stopped Player or a port off on purpose presents nothing."""

def presented(photo: FramePhoto | None, live: Presenting | None) -> bool:
    """Whether the plan's photo on screen is the layer the Player presents: `live` names
    `photo.assignment_id` (FramePhoto.presented)."""
```

```python
# central/home_routes.py
HOME_RETRY_MS: Final = 1000      # the stream's `retry:`: how soon the browser reconnects after a cut

def mount_home_routes(app: FastAPI, *, admin: Any, home: HomeQueries, wakes: HomeWakes) -> None:
    """Declare both routes. GET HOME_CHANGES (admin at connect): `text/event-stream`, headers
    `Cache-Control: no-store` and `X-Accel-Buffering: no`; first `retry: HOME_RETRY_MS`, then one
    `event: home` with an empty `data:` line each time `wakes.after(seen)` returns (a burst of wakes
    while the client is slow is one event); it reads no database and ends when the client goes."""
```

## Behaviour the tests hold

- The Player puts `presenting` on its line the main-loop turn after the compositor takes the draw of a new topmost photo layer, and only then (a still drawn on every tick puts nothing; a light change still puts, as today).
- A continuation slot is stated under its own id with its source's photo; a fade states the incoming layer once it can be seen; a black layer on top states None, a semi-transparent one leaves the photo under it stated.
- Central records the value; Home serves `presenting` verbatim while the Frame shows, and None for a Node not reached, a Player not Running, a port off on purpose, or a report for another generation; `FramePhoto.presented` is True exactly when that served value names the plan's layer.
- The stored change of a presented layer notifies `photo_wall_home` once per commit; a changed light, a repeated value or another Node's line notifies nothing; the status step notifies once when it keeps a changed word and never when it keeps nothing.
- The changes stream answers 401 signed out, opens with `retry:`, sends one `home` per wake (none without), and frees its task when the client disconnects.
- The thumbnail of a presented photo is served by the existing route from Central's origin; neither Home's document nor the thumbnail answer carries an Immich address (no `http` URL other than Central's, no `Location`).

## Acceptance tests and one mutation probe each

| Criterion | Test | Mutation probe |
|---|---|---|
| The Player reports the presented asset (roadmap) | `tests/integration/test_node_bus_presenting.py::test_the_player_states_the_photo_it_presents_and_central_serves_it` (a Node on the shipped configuration, the Player started on a recording renderer as `test_central_error_tracer.py` does, Central's worker recording, Central's app answering Home) | make `presented` pick the bottom-most visible layer |
| Central serves its thumbnail; the browser never gets an Immich address (roadmap) | same file, `::test_home_names_only_centrals_thumbnail_of_the_presented_photo` | serve `presenting.asset_id` as the Immich asset id in Home's document |
| The tile's event within the bus round trip | same file, `::test_a_new_presented_photo_reaches_the_changes_stream` (a stream opened on Central's app under uvicorn hears `home` after the Player presents the next layer) | drop `PresentingWakes` from `record_judges` |
| A legal report always fits the cap | `tests/test_node_state_presenting.py::test_sixteen_reports_at_their_longest_fit` and `::test_presenting_only_while_showing` | lower `FRAME_REPORTS_BYTES` to 8 KiB; drop the `frame_report_presenting` check |
| Topmost visible photo layer, its `since` kept | `tests/test_executor.py::test_presented_is_the_topmost_visible_photo_since_it_became_so` | reset `since` on every tick |
| Put on change only | `tests/test_player_service.py::test_presenting_is_put_once_per_new_layer` | put `frames` on every turn |
| Served only while the Frame shows | `tests/test_frame_status_policy.py::test_live_photo_follows_frame_showing` (table: Running, Stopped, not stated, port off, disconnected) | return the report's `presenting` unconditionally |
| `presented` from the statement | `tests/test_frame_status_store.py::test_presented_follows_the_players_statement` (DB) | keep reading `shown_photos` |
| NOTIFY only on a changed presented layer | `tests/test_home_wakes.py::test_notifies_only_when_a_presented_layer_changes` (DB: LISTEN on a real connection) | compare whole reports instead of the projection |
| StatementWakes unchanged by the refactor | `tests/test_node_statement_wakes.py` as is, plus `::test_a_presented_change_alone_wakes_no_scheduler` | add `presenting` to `StatementWakes`' projection |
| Status step notifies Home | `tests/test_frame_status_store.py::test_keeping_a_word_notifies_home_once` (DB) | notify on every tick |
| The stream route | `tests/test_home_routes.py::test_changes_stream_sends_one_event_per_wake_and_ends_with_the_client` (a fake `HomeWakes`) and `::test_changes_stream_refuses_a_signed_out_reader` | send an event at connect |

## Checks

ruff, lint-imports ("Frame status is pure": `policy.py` imports only `contracts`; the Player imports no `central`), check_docs; the unit tests above; the DB tier for the DB tests and `tests/test_frame_status_store.py tests/test_skip_never_show.py`; the Node bus tier for `tests/integration/test_node_bus_presenting.py` and `tests/integration/test_central_error_tracer.py` (the Player rig it shares); the browser tier for `tests/browser/test_home_browser.py` (your `home_house.py` change must keep it green, `test_skip_is_acknowledged_then_presented` above all). Galleria's own tier (`galleria_tests`, its own environment) for the schema major: run it, or list it NOT RUN. On macOS a failure in `appliance/kernel/clock.py` (no CLOCK_BOOTTIME) is environmental.

Write load (owner's top priority): no new write per photo beyond the existing `node_states` row and the link's cursor; prove it in the integration test by counting `node_states` writes for one Frame over two photo changes (exactly two for `frames`, the light held still).

Commit: `feat: the Player states what it presents, and Home hears it` with the trailer, paths named.
