"""A Frame's status over PostgreSQL (decision 0036; central/infra/frame_status_store.py): the
scheduler's `status` step keeps since when each Frame's word began, in `frame_status` (migration
132), and Home reads it.

A tick that changes nothing writes nothing; a changed word writes one row and one record in
Central's event log; `since` survives a Central restart; Home's read never writes.

The facts are recorded as Central records them: what the Node, its Player and its ports state through
the real link store (support/node_statements.py), the Player's contact through its own store.

A Frame's word follows those statements (decision 0038, step 7). `READS` is what each code the wall shows
makes of a Frame, written out.

Mutation probes: make `record` keep every Frame on every tick (drop the key comparison) -> the
unchanged tick writes a row and an event; stamp `since` with the tick's time on every write of an
unchanged key -> `since` moves after the restart; `dark` takes the Frame's report whatever its generation
-> an earlier binding's reason names the cause; `cable_word` without its two conditions -> a cable test fails;
`heard_layers_in` reads a Node that went -> the link test fails.
"""
from __future__ import annotations

import asyncio
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from support.devices import node_of, seed_device
from support.frame_media import seed_variant
from support.measured_photos import measure_all
from support.node_statements import (
    DARK,
    MNN,
    PORT,
    SINCE,
    UNKNOWN_PORT,
    black_port,
    display_says,
    display_state,
    frame_report,
    frames_say,
    goes_dark,
    node_says,
    node_state,
    on_the_hub,
    player_says,
    player_state,
    port_out,
    port_says,
    port_state,
    read_by_central,
    says,
)
from support.output_answers import carried_out, report_judges
from support.photo_pools import fixture_connection, library_of, photo, seed_pool, seed_source
from support.pi_reboots import BOOT
from support.position import save_position
from test_registry import ADMIN, enroll, frame, hello

from central.app import create_app
from central.content_catalog.catalog import device_id_for_serial
from central.coordination import Coordinator
from central.db import DatabaseTransactionClock, ProcessTransactionClock
from central.fleet.nothing_drawn import port_shows
from central.fleet.pi_reboot import NODE_REBOOT_SECONDS, REBOOT_ACTION, REBOOT_ASKED_ACTION
from central.frame_status.model import (
    CentralCause,
    LibraryCause,
    NodeCause,
    OverrideKind,
    ProblemCode,
    ProgressStep,
    Row,
    SceneCause,
    SetupStep,
    StatusWord,
)
from central.frame_status.policy import CAUSES, frame_status, house_status
from central.frame_status.ports import (
    Hub,
    OnTheWay,
    Preparation,
    SourceTrouble,
    facts_of,
)
from central.frame_status.views import HomeView
from central.home_routes import HOME
from central.infra.events import link_action_in
from central.infra.frame_status_store import PgFrameStatus, PgStatusReading
from central.infra.home_wakes import HOME_CHANNEL
from central.infra.house_store import seed_house
from central.infra.planning_outcome_store import PgPlanningOutcome
from central.infra.player_contact_store import closed_in, opened_in
from central.infra.power_store import PgPower
from central.infra.shown_history_store import PgShownHistory
from central.infra.wall_action_store import PgWallActions
from central.photo_library.model import ContactRefused, SourceQuery, Unreachable
from central.runtime import Contribution, Scene
from central.runtime_store import RuntimeStore
from contracts.fault_order import shown_on_the_wall
from contracts.layers import (
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortConnection,
    PortReason,
)
from contracts.node_link import Pipe
from contracts.node_observation import HostMetricsState, HostMetricV2, encode_host_metrics_state
from contracts.node_output import Power, PowerResult, output_report_key
from contracts.node_player import PlayerState
from contracts.node_ports import PortState
from contracts.node_state import HOST_LINE, HOST_METRICS_KEY, Presenting

pytestmark = pytest.mark.db

SERIAL = "10000000d4a3e136"
AT = 1100.0                                # Central's clock once `_wall` stands
OPERATOR = "person:op_abcdefghijklmnop"
HOME_STATEMENTS_BEFORE = 33                # Home for `_playing_wall`, counted at 3fab22b2
# Decision 0036, slice 3: the wall actions' reads with no photo on screen (the Frames, the pauses, the
# offers, the Players' Frame reports, Home's pauses): a fixed number, none per Frame.
WALL_ACTION_STATEMENTS = 5


def _status(registry, failing_steps=lambda: (), wake=lambda: None) -> PgFrameStatus:
    """The store as central/app.py wires it (a new one is a Central restart)."""
    return PgFrameStatus(registry.db, registry.clock, times=DatabaseTransactionClock(),
                         inventory=registry.inventory_in, plans=Coordinator(registry.db, registry.clock).frame_plans_in,
                         runtime=RuntimeStore.read_in, wake=wake, failing_steps=failing_steps)


def _wall(registry, *, player: PlayerState | None = player_state(), ports: tuple[PortState, ...] = (port_state(),)) -> dict:
    """One Node with the Frame "hall" bound and positioned, and an unbound Frame "spare": on Central's hub, its
    bus read, its `player` and `ports` stated (running, connected), enrolled longer ago than a Player
    may take to say anything. It is `AT` then."""
    device = device_id_for_serial(SERIAL)
    seed_house(registry.db, DatabaseTransactionClock())
    with registry.db.transaction() as conn:
        seed_device(conn, device, SERIAL)
    enrolled = enroll(registry, device_id=device)[0]
    hello(registry, enrolled)
    frame(registry, "hall")
    frame(registry, "spare")
    registry.bind("hall", node_of(registry, enrolled["player_id"]), PORT, expected_generation=0, by="console")
    save_position(registry, "hall")
    with registry.db.transaction() as conn:
        opened_in(conn, enrolled["player_id"], enrolled["authority_epoch"], registry.clock.utc())
    on_the_hub(registry, SERIAL)
    read_by_central(registry, SERIAL)
    if player is not None:
        player_says(registry, SERIAL, player)
    for port in ports:
        port_says(registry, SERIAL, port)
    registry.clock.advance(AT - registry.clock.utc())
    return enrolled


def _plays(registry) -> None:
    """A Scene that targets "hall" plays now: a picture is to play on it (the Runtime's own fact)."""
    runtime = Coordinator(registry.db, registry.clock).runtime
    runtime.command("set_scene", Scene(scene_id="evenings", loop=True, cycle_seconds=60, contributions=(
        Contribution(target="frame:hall", kind="media", source_refs=("library:1",)),)), by="console")
    runtime.command("activate", "evenings", "now-1", registry.clock.utc(), by="console")


def _rows(registry) -> dict[str, dict]:
    with registry.db.transaction() as conn:
        return {row["frame_id"]: dict(row) for row in conn.execute("SELECT * FROM frame_status").fetchall()}


def _events(registry) -> list[dict]:
    with registry.db.transaction() as conn:
        return [row["body"] for row in conn.execute(
            "SELECT body FROM events WHERE kind='frame-status' ORDER BY id").fetchall()]


def _frame(home: HomeView, frame_id: str):
    return next(place.status for wall in home.walls for place in wall.frames if place.frame_id == frame_id)


def test_a_tick_that_changes_nothing_writes_nothing(registry):
    _wall(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    status = _status(registry)
    assert status.record() == 2                      # the first tick keeps both Frames
    rows, events = _rows(registry), _events(registry)
    assert (rows["hall"]["word"], rows["hall"]["because"], rows["hall"]["problem"]) == ("showing", "showing", None)
    assert (rows["spare"]["word"], rows["spare"]["setup"], rows["spare"]["because"]) == (None, "needs-a-pi", "setup")
    assert rows["hall"]["since"] == rows["spare"]["since"] == AT
    assert {row["created_by"] for row in rows.values()} == {"scheduler"} and len(events) == 2
    registry.clock.advance(30)
    frames_say(registry, SERIAL, frame_report("hall"))              # the Player says the same again
    assert status.record() == 0
    assert (_rows(registry), _events(registry)) == (rows, events)
    status.home()                                    # a read never writes
    assert (_rows(registry), _events(registry)) == (rows, events)


def test_a_changed_word_writes_one_row_and_one_event(registry):
    _wall(registry)
    _plays(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    status = _status(registry)
    status.record()
    before = _rows(registry)
    registry.clock.advance(40)
    frames_say(registry, SERIAL, frame_report("hall", showing=False))
    assert status.record() == 1
    rows, events = _rows(registry), _events(registry)
    assert rows["spare"] == before["spare"]
    assert (rows["hall"]["word"], rows["hall"]["because"], rows["hall"]["problem"], rows["hall"]["since"]) == (
        "not-showing", "not-on-screen", "picture-not-on-screen", AT + 40)
    assert rows["hall"]["created_at"] == before["hall"]["created_at"] and rows["hall"]["changed_at"] >= before["hall"]["changed_at"]
    assert len(events) == 3 and events[-1] == {
        "frame_id": "hall", "word": "not-showing", "setup": None, "row": "not-on-screen",
        "problem": "picture-not-on-screen", "since": AT + 40}
    # The same word for another problem is a change too, and the word has stood all the same: the Player's statement now says why.
    player_says(registry, SERIAL, ENDED)
    port_says(registry, SERIAL, black_port())
    registry.clock.advance(5)
    assert status.record() == 1
    assert (_rows(registry)["hall"]["problem"], _rows(registry)["hall"]["since"], len(_events(registry))) == (
        "app-absent", AT + 40, 4)


PI = device_id_for_serial(SERIAL)
# What each statement of a Node makes of the Frame: (word, row, its problem as kept, where its cause is stated, progress).
NOT, LOOK, WAIT = StatusWord.NOT_SHOWING, StatusWord.NEEDS_A_LOOK, StatusWord.GETTING_READY
THE_NODE, THE_PLAYER, THE_PORT = (NodeCause(device_id=PI, part=part) for part in ("node", "player", PORT))
SHOWN = (StatusWord.SHOWING, Row.SHOWING, None, None, None)
NOT_ON_SCREEN = (NOT, Row.NOT_ON_SCREEN, ProblemCode.PICTURE_NOT_ON_SCREEN, None, None)
PORT_STATES_NONE = (*NOT_ON_SCREEN[:3], THE_PORT, None)         # the port states no picture, and no reason yet
NO_INSTRUCTION = (NOT, Row.DARK, ProblemCode.NO_INSTRUCTION, CentralCause(), None)
NOT_TOLD = (NOT, Row.DARK, ProblemCode.APP_ABSENT, THE_PORT, None)
UNPLUGGED = (NOT, Row.DARK, ProblemCode.DISPLAY_DISCONNECTED, THE_PORT, None)
GONE = (NOT, Row.DARK, ProblemCode.APP_ABSENT, THE_PLAYER, None)
FROZEN = (NOT, Row.DARK, ProblemCode.APP_UNRESPONSIVE, THE_PLAYER, None)
# Its software could not be prepared: the Node's start failed, and the Node states it with Reboot.
UNPREPARED = (NOT, Row.DARK, ProblemCode.APP_ABSENT, THE_NODE, None)
NO_REPORT = (StatusWord.CANT_TELL, Row.NOTHING_KNOWN, ProblemCode.NO_REPORT, THE_NODE, None)
LINK_DOWN = (StatusWord.CANT_TELL, Row.PI_NOT_HEARD, ProblemCode.PI_NOT_LINKED, THE_NODE, None)
STARTING = (WAIT, Row.ON_THE_WAY, None, None, ProgressStep.STARTING)
READS = {
    "app_absent": GONE,
    "app_unresponsive": FROZEN,
    "app_descriptor_limit": (NOT, Row.DARK, ProblemCode.APP_DESCRIPTOR_LIMIT, THE_PLAYER, None),
    "frame_no_renderer": (NOT, Row.DARK, ProblemCode.CANNOT_DRAW, THE_PLAYER, None),
    "frame_cannot_draw": (NOT, Row.DARK, ProblemCode.CANNOT_DRAW, THE_PORT, None),
    "screen_not_told": NOT_TOLD,
    "no_frame_placed": NO_INSTRUCTION,
    "frame_no_plan": NO_INSTRUCTION,
    "frame_no_time": (NOT, Row.DARK, ProblemCode.PI_CLOCK, THE_PORT, None),
    "frame_not_started": (WAIT, Row.DARK, None, None, ProgressStep.WAITING_TO_START),
    "frame_no_photo": (NOT, Row.DARK, ProblemCode.PHOTO_NOT_ARRIVED, THE_PORT, None),
    "frame_no_content": (LOOK, Row.DARK, ProblemCode.NO_PHOTOS, SceneCause(scene_id="evenings"), None),
    "nothing_to_show": (NOT, Row.DARK, ProblemCode.DARK_UNKNOWN, None, None),
}
# The two codes of the catalogue that never tint the wall.
NEVER_DARK = {"software_renderer": PlayerNote.NO_GRAPHICS_PROCESSOR, "app_resource_exhausted": PlayerNote.LOW_ON_OPEN_FILES}
ENDED = player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED, wrong_since=SINCE)
NOT_ANSWERING = player_state(PlayerWord.NOT_RESPONDING, wrong_since=SINCE)
NO_PLAYER_THERE = black_port(why_nothing=PortReason.NO_PLAYER)


def _hall(registry):
    return _frame(_status(registry).home(), "hall")


def _kept_problem(registry) -> ProblemCode | None:
    """What is wrong with "hall", as the `status` step would keep it now."""
    with registry.db.read_snapshot() as conn:
        reading = PgStatusReading(conn, registry.clock.utc(), times=DatabaseTransactionClock(), inventory=registry.inventory_in,
                                  plans=Coordinator(registry.db, registry.clock).frame_plans_in, runtime=RuntimeStore.read_in, failing_steps=lambda: (),
                                  actions=PgWallActions(registry.db, registry.clock))
        frames, house = facts_of(reading)
        return frame_status(frames["hall"], house, reading.now).key.problem


def _reading_of(registry) -> tuple:
    hall = _hall(registry)
    return hall.word, hall.because.row, _kept_problem(registry), hall.cause_at, hall.progress and hall.progress.step


def _playing_wall(registry) -> dict:
    """`_wall` with a Scene on "hall" and its Player reporting the picture on screen."""
    player = _wall(registry)
    _plays(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    return player


def test_every_code_the_wall_shows_is_held_to_its_reading():
    assert set(READS) == set(DARK) == set(CAUSES) - set(NEVER_DARK)


@pytest.mark.parametrize("code", sorted(READS))
def test_a_dark_frame_reads_by_the_cause_the_wall_shows(registry, code):
    _playing_wall(registry)
    goes_dark(registry, SERIAL, code, frame_report("hall"))
    assert _reading_of(registry) == READS[code]


@pytest.mark.parametrize("code", sorted(NEVER_DARK))
def test_a_note_beside_a_drawn_picture_leaves_the_frame_showing(registry, code):
    _playing_wall(registry)
    player_says(registry, SERIAL, player_state(notes=(NEVER_DARK[code],)))
    assert _reading_of(registry) == SHOWN


@pytest.mark.parametrize(("player", "port", "reads"), [
    # Off on purpose: no fault is named, the Frame's report speaks, and its port is where it stands.
    (player_state(), black_port(why_nothing=PortReason.OFF_ON_PURPOSE, picture_due_since=None, nothing_since=None), PORT_STATES_NONE),
    (player_state(), port_out(), UNPLUGGED),
    (ENDED, port_out(), GONE),
    (NOT_ANSWERING, port_out(), FROZEN),
    # Nobody knows what the Player does, or it never had software to start: the port has heard of none.
    (player_state(PlayerWord.CANT_TELL), NO_PLAYER_THERE, NOT_TOLD),
    (player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.NOT_PREPARED), NO_PLAYER_THERE, UNPREPARED),
    # Within the allowed time nothing is said of it yet, whatever the statements hold.
    (player_state(), black_port(why_nothing=PortReason.NO_PLAYER, picture_due_since=None, nothing_since=None), PORT_STATES_NONE),
    # The display controller is down: the Player's own word stands.
    (ENDED, UNKNOWN_PORT, GONE),
    (NOT_ANSWERING, UNKNOWN_PORT, FROZEN),
    # A new run on a port long dark: it is starting, and the card says nothing either.
    (player_state(PlayerWord.STARTING_UP), black_port(), STARTING),
    (player_state(PlayerWord.STARTING_UP), NO_PLAYER_THERE, STARTING),
], ids=["off", "unplugged", "unplugged-and-stopped", "unplugged-and-frozen", "unknown-player", "never-prepared", "not-yet",
        "unspoken-for-and-stopped", "unspoken-for-and-frozen", "starting-up", "starting-up-not-told"])
def test_a_frame_whose_player_reports_nothing_drawn_reads_by_its_layers(registry, player, port, reads):
    _playing_wall(registry)
    player_says(registry, SERIAL, player)
    port_says(registry, SERIAL, port)
    frames_say(registry, SERIAL, frame_report("hall", showing=False))
    assert _reading_of(registry) == reads


def test_only_what_is_said_of_the_frame_as_it_is_placed_now_names_its_cause(registry):
    """Another port's darkness, a reason stated for an earlier binding, and a statement that does not
    decode are none of this Frame's cause."""
    _playing_wall(registry)
    goes_dark(registry, SERIAL, "frame_no_plan", frame_report("cellar", "HDMI-A-2"))
    frames_say(registry, SERIAL, frame_report("hall", showing=False))
    assert _reading_of(registry) == NOT_ON_SCREEN
    port_says(registry, SERIAL, black_port())
    frames_say(registry, SERIAL, frame_report("hall", showing=False, generation=2, not_drawn=PlayerReason.NO_PLAN))
    assert _reading_of(registry) == READS["nothing_to_show"]       # nobody says why
    frames_say(registry, SERIAL, frame_report("hall", showing=False, not_drawn=PlayerReason.NO_PLAN))
    assert _reading_of(registry) == NO_INSTRUCTION
    says(registry, SERIAL, "display", "port-HDMI-A-1", b"not a statement")
    assert _reading_of(registry) == NOT_ON_SCREEN


def _meant_off(registry):
    """All off holds every Frame's display off."""
    PgPower(registry.db, times=DatabaseTransactionClock()).all_off(uuid4(), by="console")


def _turned_off(registry) -> None:
    """The display line reports its display off, as Central's Output document asks."""
    report = asyncio.run(carried_out(registry.db, SERIAL, PORT, MNN, PowerResult.CONFIRMED, Power.OFF))
    says(registry, SERIAL, "display", output_report_key(PORT), report, report_judges())


@pytest.mark.parametrize("word", [DisplayWord.ON, DisplayWord.CANT_TELL])
def test_a_cable_out_by_day_is_not_showing_whatever_the_player_reports(registry, word):
    """Acceptance 1: also a Display known to drop its signal, which is meant to be on now."""
    _playing_wall(registry)
    display_says(registry, SERIAL, display_state(word=word, drops_signal_when_off=True))
    port_says(registry, SERIAL, port_out())
    assert _reading_of(registry) == UNPLUGGED


def test_a_cable_out_while_the_display_is_meant_off_needs_a_look_unless_that_display_drops_its_signal(registry):
    """Acceptance 1. The same two statements of a Display that leaves its port when off say nothing of a
    cable: nobody can tell, and no problem is raised."""
    _playing_wall(registry)
    _meant_off(registry)
    port_says(registry, SERIAL, port_out())
    display_says(registry, SERIAL, display_state(word=DisplayWord.CANT_TELL))
    hall = _hall(registry)
    assert (hall.word, hall.because.row, _kept_problem(registry)) == (
        LOOK, Row.WONT_SHOW, ProblemCode.DISPLAY_DISCONNECTED)
    display_says(registry, SERIAL, display_state(word=DisplayWord.CANT_TELL, drops_signal_when_off=True))
    assert _kept_problem(registry) is None
    _turned_off(registry)
    assert (_hall(registry).word, _hall(registry).because.row) == (StatusWord.RESTING, Row.RESTING)
    display_says(registry, SERIAL, display_state(word=DisplayWord.CANT_TELL))
    assert _hall(registry).because.row is Row.WONT_SHOW


@pytest.mark.parametrize(("state", "reads"), [(ENDED, GONE), (NOT_ANSWERING, FROZEN)])
def test_a_dead_players_last_report_counts_at_once_for_nothing(registry, state, reads):
    """Acceptance 2: no allowed time passes first."""
    _playing_wall(registry)
    assert _reading_of(registry) == SHOWN
    player_says(registry, SERIAL, state)
    assert _reading_of(registry) == reads


def test_a_restart_reads_getting_ready_and_never_names_central_or_the_link(registry):
    """Acceptance 3, state by state as the Node states it: the old run is stopped for a person (Starting
    up at once), the port goes dark and hears of no Player, the new run starts up and answers on a port still dark past its
    time, reports nothing drawn, then draws."""
    _playing_wall(registry)
    seen = []

    def read() -> None:
        hall = _hall(registry)
        seen.append(hall.word)
        assert hall.because.row is not Row.PI_NOT_HEARD
        assert hall.cause_at != CentralCause(), hall

    starting = player_state(PlayerWord.STARTING_UP)
    for step in (lambda: player_says(registry, SERIAL, starting), lambda: port_says(registry, SERIAL, black_port(nothing_since=None)),
                 lambda: port_says(registry, SERIAL, NO_PLAYER_THERE),
                 lambda: frames_say(registry, SERIAL, frame_report("hall", showing=False))):
        step()
        read()
    assert set(seen) == {WAIT}
    player_says(registry, SERIAL, player_state())       # it answers; the port has not heard of it yet
    read()
    port_says(registry, SERIAL, black_port())
    frames_say(registry, SERIAL, frame_report("hall", showing=False, not_drawn=PlayerReason.PHOTO_NOT_ARRIVED))
    read()
    port_says(registry, SERIAL, port_state())
    frames_say(registry, SERIAL, frame_report("hall"))
    read()
    assert seen[-1] is StatusWord.SHOWING


def test_a_link_that_went_is_said_at_once_and_nothing_said_before_it_is_read(registry):
    """Acceptance 4. A port nobody states leaves the Player's report standing. What the Node said before it went
    (its Player ended) is not read after."""
    _wall(registry, ports=())
    frames_say(registry, SERIAL, frame_report("hall"))
    assert _reading_of(registry) == SHOWN
    player_says(registry, SERIAL, ENDED)
    on_the_hub(registry, SERIAL, linked=False, at=AT - 20)
    hall = _hall(registry)
    assert (_reading_of(registry), hall.since) == (LINK_DOWN, AT)


def test_a_frame_report_counts_only_once_the_pipe_that_carries_it_has_been_read(registry):
    """A rebooted Node whose fleet link has read its bus while its show link (the Player's line, with
    `frames`) has not: what an earlier start reported is no word for now, so the Frame is never Showing on
    it (central/fleet/node_bus_presence.py `BusLink.frames_read`)."""
    _playing_wall(registry)
    with registry.db.transaction() as conn:
        conn.execute("UPDATE node_links SET reached_pipes=%s", ([Pipe.FLEET.value],))
    word, row, *_ = _reading_of(registry)
    assert (word, row) == (StatusWord.CANT_TELL, Row.NOTHING_KNOWN)
    read_by_central(registry, SERIAL)
    assert _reading_of(registry) == SHOWN


def test_a_node_linked_and_not_read_yet_is_cant_tell_and_one_whose_leaf_went_is_out_of_reach(registry):
    """Bench findings: for up to a minute the Frame read "has reported nothing" while the Node's page said
    Offline; and for about 2 s after the hub came back the Node read Offline though it never left. The
    Node's reach is one judge's (central/fleet/node_bus_presence.py), also here: linked and not read yet
    is Can't tell on both, its leaf gone is out of reach."""
    _playing_wall(registry)
    with registry.db.transaction() as conn:
        conn.execute("UPDATE node_links SET reached_pipes='{}'")
    assert _reading_of(registry) == NO_REPORT
    assert _hall(registry).cause_at == NodeCause(device_id=PI, part="node")
    on_the_hub(registry, SERIAL, linked=False)
    assert _reading_of(registry) == LINK_DOWN
    on_the_hub(registry, SERIAL)
    read_by_central(registry, SERIAL)
    assert _reading_of(registry) == SHOWN


def _rests(registry) -> tuple:
    hall = _hall(registry)
    return hall.word, hall.because.row, hall.because.power


def test_a_port_off_on_purpose_is_resting_by_night_and_while_it_turns_on(registry):
    """Bench finding: Can't tell for the seconds before Central heard the result, and again at 07:00. The
    Player's last report still says showing: it is not (contracts/layers.py `frame_showing`)."""
    _playing_wall(registry)
    port_says(registry, SERIAL, black_port(why_nothing=PortReason.OFF_ON_PURPOSE, picture_due_since=None, nothing_since=None))
    assert _rests(registry) == (StatusWord.RESTING, Row.RESTING, None)           # wanted on: its screen is still off
    _meant_off(registry)
    assert _rests(registry) == (StatusWord.RESTING, Row.RESTING, "hold")         # no result heard yet
    report = asyncio.run(carried_out(registry.db, SERIAL, PORT, MNN, PowerResult.DID_NOT_ANSWER, Power.OFF))
    says(registry, SERIAL, "display", output_report_key(PORT), report, report_judges())
    hall = _hall(registry)
    assert (hall.word, hall.because.row, hall.cause_at) == (
        LOOK, Row.DISPLAY_STAYED_ON, NodeCause(device_id=PI, part=PORT))


@pytest.mark.parametrize(("player", "port", "part"), [
    (player_state(), black_port(why_nothing=PortReason.NO_PLAYER, picture_due_since=None, nothing_since=None), PORT),
    (player_state(notes=(PlayerNote.CANNOT_DRAW,)), black_port(nothing_since=None), "player"),
    (player_state(), port_state(), None)], ids=["the-port", "the-player", "nobody"])
def test_a_picture_not_on_screen_leads_to_the_layer_that_explains_it_first(registry, player, port, part):
    """Also before it counts, so before the wall shows it (contracts/fault_order.py)."""
    _playing_wall(registry)
    player_says(registry, SERIAL, player)
    port_says(registry, SERIAL, port)
    frames_say(registry, SERIAL, frame_report("hall", showing=False))
    place = None if part is None else NodeCause(device_id=PI, part=part)
    assert _reading_of(registry) == (NOT, Row.NOT_ON_SCREEN, ProblemCode.PICTURE_NOT_ON_SCREEN, place, None)


def test_reports_that_keep_coming_never_move_since_when_nobody_can_tell(registry):
    """Bench finding: Can't tell's since moved at each report, 13 s and more at a time, before and after the
    step had kept the word. Mutation probe: let the row begin at the last report."""
    _wall(registry)
    _plays(registry)
    status, seen = _status(registry), []
    frames_say(registry, SERIAL)                                   # it states its Frames, and not this one
    status.record()
    for _ in range(3):
        registry.clock.advance(13)
        frames_say(registry, SERIAL, frame_report("cellar", "HDMI-A-2"))
        seen.append(_frame(status.home(), "hall"))
    assert {(each.because.row, each.since) for each in seen} == {(Row.NOTHING_KNOWN, AT)}
    # Its Node goes: the same word for another cause, kept, with the same since.
    on_the_hub(registry, SERIAL, linked=False, at=AT + 39)
    assert status.record() == 1 and len(_events(registry)) == 3
    row = _rows(registry)["hall"]
    assert (row["word"], row["problem"], row["since"]) == ("cant-tell", "pi-not-linked", AT)


def test_home_wakes_the_scheduler_once_for_a_change_not_kept_yet_and_never_writes(registry):
    """What only time brings (a hold that ended, a limit passed) notifies nobody: the read that sees it does."""
    _playing_wall(registry)
    woken: list[bool] = []
    status = _status(registry, wake=lambda: woken.append(True))
    status.home()
    assert (len(woken), _rows(registry)) == (1, {})
    status.record()
    status.home()
    assert len(woken) == 1


def test_a_silent_session_decides_no_word(registry):
    """Acceptance 5: the Player has had no session with Central for an hour; its Node is online and says it runs."""
    player = _playing_wall(registry)
    with registry.db.transaction() as conn:
        closed_in(conn, player["player_id"], player["authority_epoch"], registry.clock.utc())
    registry.clock.advance(3600)
    assert _reading_of(registry) == SHOWN


def test_the_nodes_own_faults_are_never_its_frames(registry):
    """Acceptance 6: they are Hardware's; the photos play."""
    _playing_wall(registry)
    node_says(registry, node_state(SERIAL, wrong=(
        NodeFault.TOO_HOT, NodeFault.LOW_POWER, NodeFault.STORAGE_LOW, NodeFault.CLOCK_NOT_SET)))
    throttled = HostMetricsState((HostMetricV2("throttled_now", 1, "boolean"), HostMetricV2("soc_temperature", 91, "celsius")))
    says(registry, SERIAL, HOST_LINE, HOST_METRICS_KEY, encode_host_metrics_state(throttled))
    assert _reading_of(registry) == SHOWN


def test_a_photo_that_has_not_arrived_is_said_with_the_cards_own_code(registry, monkeypatch):
    """Acceptance 7: before the Player's time is up, Getting ready 0 of 17; once it states it, what the card
    says, also while none of the 17 is prepared."""
    _playing_wall(registry)
    monkeypatch.setattr(PgStatusReading, "preparation", lambda reading: {"hall": Preparation(17, 0, 0)})
    frames_say(registry, SERIAL, frame_report("hall", showing=False))
    hall = _hall(registry)
    assert (hall.word, hall.progress.step, hall.progress.done, hall.progress.total) == (
        WAIT, ProgressStep.PREPARING_PHOTOS, 0, 17)
    goes_dark(registry, SERIAL, "frame_no_photo", frame_report("hall"))
    assert _reading_of(registry) == READS["frame_no_photo"]
    player, _ = DARK["frame_no_photo"]
    card = shown_on_the_wall(port_shows(player, black_port(), frame_report(
        "hall", showing=False, not_drawn=PlayerReason.PHOTO_NOT_ARRIVED)))
    assert card.code == "frame_no_photo"


def test_a_node_that_states_no_player_is_cant_tell(registry):
    """Acceptance 9: an older release. What its Player reported is no word for now."""
    _wall(registry, player=None)
    frames_say(registry, SERIAL, frame_report("hall"))
    assert _reading_of(registry) == NO_REPORT


def test_home_asks_no_more_of_the_database_than_it_did(registry, monkeypatch):
    """Acceptance 10: Central at 3fab22b2 made HOME_STATEMENTS_BEFORE for this wall; slice 3 adds the
    wall actions' fixed reads."""
    _playing_wall(registry)
    status, asked = _status(registry), []
    execute = psycopg.Cursor.execute
    monkeypatch.setattr(psycopg.Cursor, "execute", lambda cursor, query, *args, **kwargs: (
        asked.append(query), execute(cursor, query, *args, **kwargs))[1])
    status.home()
    assert 0 < len(asked) <= HOME_STATEMENTS_BEFORE + WALL_ACTION_STATEMENTS, len(asked)


def test_a_black_frame_no_scene_targets_is_resting_and_one_a_scene_targets_is_not_showing(registry):
    """Whether a picture is to play on a Frame is the Runtime's fact, read with the rest: a Frame no
    Scene targets is black on purpose (its Player states no cause), so it is Resting and the house
    is All good; the same report once a Scene targets it is Not showing. A Scene that blacks the
    Frame wants no picture either."""
    _wall(registry)
    frames_say(registry, SERIAL, frame_report("hall", showing=False))
    status = _status(registry)
    home = status.home()
    hall = _frame(home, "hall")
    assert (hall.word, hall.because.row, hall.cause_at) == (StatusWord.RESTING, Row.NOTHING_WANTED, None)
    assert (home.house.word, home.house.problems) == ("all-good", ())
    status.record()
    assert (_rows(registry)["hall"]["word"], _rows(registry)["hall"]["because"]) == ("resting", "nothing-wanted")
    runtime = Coordinator(registry.db, registry.clock).runtime
    runtime.command("set_scene", Scene(scene_id="dark", loop=True, cycle_seconds=60, contributions=(
        Contribution(target="frame:hall", kind="black"),)), by="console")
    runtime.command("activate", "dark", "now-0", registry.clock.utc(), by="console")
    assert _frame(status.home(), "hall").because.row is Row.NOTHING_WANTED
    registry.clock.advance(1)
    _plays(registry)                                 # admitted later, so it wins the Frame
    wanted = _frame(status.home(), "hall")
    assert (wanted.word, wanted.because.row) == (StatusWord.NOT_SHOWING, Row.NOT_ON_SCREEN)


def test_home_carries_photo_can_and_overrides(registry):
    """Decision 0036, As built: slice 3: each Frame's place carries the photo Central's plan shows on
    it and what may be asked of it (`can`, the commands' own rule); the overrides carry a pause (who,
    until when) and a Show now takeover by whom it was started and until its end."""
    _wall(registry)
    pool = [photo(f"p{index}", taken_at=registry.clock.utc() - index, width=3840, height=2160) for index in range(3)]
    seed_pool(registry, "library:1", pool)
    measure_all(registry, pool)
    for index, item in enumerate(pool):
        seed_variant(registry, item.asset_id, f"{index:064x}")
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="evenings", loop=True, cycle_seconds=60, contributions=(
        Contribution(target="frame:hall", kind="media", source_refs=("library:1",)),)), by="console")
    ends_at = registry.clock.utc() + 600
    coordinator.runtime.activate("evenings", "now-1", by=OPERATOR, frames=None, ends_at=lambda _: ends_at)
    coordinator.advance()
    frames_say(registry, SERIAL, frame_report("hall"))
    place = _place(_status(registry).home(), "hall")
    assert place.photo is not None and place.photo.asset_id in {item.asset_id for item in pool}
    assert (place.photo.secured, place.can) == (False, ("never-show", "pause", "skip"))
    assert _place(_status(registry).home(), "spare").can == ()
    view = PgWallActions(registry.db, registry.clock).pause(("hall",), uuid4(), 3600, by=OPERATOR)
    home = _status(registry).home()
    assert _place(home, "hall").can == ("carry-on", "never-show")
    pause = next(each for each in home.overrides if each.kind is OverrideKind.PAUSE)
    assert (pause.id, pause.frame_ids, pause.by, pause.until) == (str(view.pause_id), ("hall",), OPERATOR, view.until)
    takeover = next(each for each in home.overrides if each.kind is OverrideKind.TAKEOVER)
    assert (takeover.frame_ids, takeover.by, takeover.until) == (("hall",), OPERATOR, ends_at)


def test_a_show_now_whose_photos_central_is_preparing_is_no_trouble(registry):
    """The bench of 2026-12-12 (errata E-LM-F-11): for 8 s after Show now, while Central prepared the
    new Scene's photo (4K, never shown), the Frame read Needs a look, "no photo placed", over the photo
    still on screen. A photo on its way is a normal change of what plays: the Frame keeps Showing with
    no problem, the planning pass names nothing for it and the house names no problem; once the copy
    is made the next pass places it. Mutation probe: leave the slot `no_photo_free` (central/wall_plan/
    assignment.py `_unfilled`, its `awaited` ignored) -> Needs a look, `no-photo-placed`."""
    _wall(registry)
    evenings = [photo(f"e{index}", taken_at=registry.clock.utc() - index, width=3840, height=2160)
                for index in range(3)]
    seed_pool(registry, "library:1", evenings)
    measure_all(registry, evenings)
    for index, item in enumerate(evenings):
        seed_variant(registry, item.asset_id, f"{index:064x}")
    party = [photo(f"party{index}", taken_at=registry.clock.utc() - index, width=3840, height=2160)
             for index in range(3)]
    seed_pool(registry, "party:1", party)
    measure_all(registry, party)                     # measured, its copies not made yet
    _plays(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.advance()
    frames_say(registry, SERIAL, frame_report("hall"))
    assert _reading_of(registry)[:2] == (StatusWord.SHOWING, Row.SHOWING)
    coordinator.runtime.command("set_scene", Scene(scene_id="party", loop=True, cycle_seconds=60, contributions=(
        Contribution(target="frame:hall", kind="media", source_refs=("party:1",)),)), by="console")
    registry.clock.advance(5)
    coordinator.runtime.activate("party", "show-now-1", by=OPERATOR, frames=None,
                                 ends_at=lambda now: now + 600)
    coordinator.advance()
    word, row, problem, *_ = _reading_of(registry)
    assert (word, row, problem) == (StatusWord.SHOWING, Row.SHOWING, None)
    with registry.db.read_snapshot() as conn:
        plans = Coordinator(registry.db, registry.clock).frame_plans_in(conn, registry.clock.utc())
    assert plans["hall"].unfilled and all(span.on_its_way for span in plans["hall"].unfilled)
    home = _status(registry).home()
    assert home.house.problems == ()
    with registry.db.read_snapshot() as conn:
        assert PgPlanningOutcome.read_in(conn).issues == ()
    for index, item in enumerate(party):             # the worker made the copies
        seed_variant(registry, item.asset_id, f"{index + 10:064x}")
    registry.clock.advance(1)
    coordinator.advance()
    placed = _place(_status(registry).home(), "hall").photo
    assert placed is not None and placed.asset_id in {item.asset_id for item in party}


def test_a_black_frame_waiting_for_a_photo_central_is_preparing_is_getting_ready(registry):
    """A Frame whose only Scene's photos are measured and not prepared yet, black: its plan holds
    only spans a photo is on its way to and no layer its Player could be preparing, and its Player,
    sent no such span (central/player_control_protocol.py `sent_plan`), states no reason. It reads
    Getting ready, preparing photos, never Not showing. Mutation probe: read no Frame as awaited
    (`PgStatusReading.awaited`) -> Not showing, picture not on screen."""
    _wall(registry)
    party = [photo(f"party{index}", taken_at=registry.clock.utc() - index, width=3840, height=2160)
             for index in range(3)]
    seed_pool(registry, "party:1", party)
    measure_all(registry, party)                     # measured, its copies not made yet
    runtime = Coordinator(registry.db, registry.clock).runtime
    runtime.command("set_scene", Scene(scene_id="party", loop=True, cycle_seconds=60, contributions=(
        Contribution(target="frame:hall", kind="media", source_refs=("party:1",)),)), by="console")
    runtime.command("activate", "party", "now-1", registry.clock.utc(), by="console")
    Coordinator(registry.db, registry.clock).advance()
    with registry.db.read_snapshot() as conn:
        plan = Coordinator(registry.db, registry.clock).frame_plans_in(conn, registry.clock.utc())["hall"]
    assert (plan.layers, all(span.on_its_way for span in plan.unfilled)) == (0, True)
    frames_say(registry, SERIAL, frame_report("hall", showing=False))
    word, row, problem, _, step = _reading_of(registry)
    assert (word, row, problem, step) == (
        StatusWord.GETTING_READY, Row.NOT_ON_SCREEN, None, ProgressStep.PREPARING_PHOTOS)


def _place(home: HomeView, frame_id: str):
    return next(place for wall in home.walls for place in wall.frames if place.frame_id == frame_id)


def _presents(assignment_id: str, asset_id: str) -> Presenting:
    return Presenting(assignment_id=assignment_id, asset_id=asset_id, since=AT - 3, window=(0.125, 0, 0.875, 1),
                      aspect=4 / 3)


def test_presented_follows_the_players_statement(registry):
    """Decision 0039: Home serves what the Player states it presents, verbatim, while the Frame shows, and the
    plan's photo is `presented` exactly when that statement names its layer: shown history (the Planner's own
    record) does not say it. A report for another generation, or a stopped Player's, presents nothing.
    Mutation probe: keep reading `shown_photos`."""
    _wall(registry)
    pool = [photo(f"p{index}", taken_at=registry.clock.utc() - index, width=3840, height=2160) for index in range(3)]
    seed_pool(registry, "library:1", pool)
    measure_all(registry, pool)
    for index, item in enumerate(pool):
        seed_variant(registry, item.asset_id, f"{index:064x}")
    _plays(registry)
    Coordinator(registry.db, registry.clock).advance()
    frames_say(registry, SERIAL, frame_report("hall"))
    status = _status(registry)
    planned = _place(status.home(), "hall").photo
    assert planned is not None and not planned.presented
    with registry.db.transaction() as conn:          # the Player's observation, which shown history keeps
        assert PgShownHistory().record_presented_in(conn, planned.assignment_id, registry.clock.utc(), by="node")
    hall = _place(status.home(), "hall")
    assert (hall.presenting, hall.photo.presented) == (None, False)
    stated = _presents(planned.assignment_id, planned.asset_id)
    frames_say(registry, SERIAL, frame_report("hall", presenting=stated))
    hall = _place(status.home(), "hall")
    assert (hall.presenting, hall.photo.presented) == (stated, True)
    other = _presents("a-continuation", pool[2].asset_id)
    frames_say(registry, SERIAL, frame_report("hall", presenting=other))
    hall = _place(status.home(), "hall")
    assert (hall.presenting, hall.photo.presented) == (other, False)
    frames_say(registry, SERIAL, frame_report("hall", generation=2, presenting=stated))
    hall = _place(status.home(), "hall")
    assert (hall.presenting, hall.photo.presented) == (None, False)
    frames_say(registry, SERIAL, frame_report("hall", presenting=stated))
    player_says(registry, SERIAL, ENDED)
    hall = _place(status.home(), "hall")
    assert (hall.presenting, hall.photo.presented) == (None, False)


def test_keeping_a_word_notifies_home_once(registry):
    """Decision 0039: the status step's commit that keeps a change tells Home once, whatever it kept; one that
    keeps nothing tells nobody. Mutation probe: notify on every tick."""
    listening = psycopg.connect(registry.db.dsn, autocommit=True)
    listening.execute(f'LISTEN "{HOME_CHANNEL}"')

    def heard() -> int:
        return len(list(listening.notifies(timeout=.2)))
    try:
        _wall(registry)
        _plays(registry)
        frames_say(registry, SERIAL, frame_report("hall"))
        status = _status(registry)
        assert (status.record(), heard()) == (2, 1)
        registry.clock.advance(30)
        frames_say(registry, SERIAL, frame_report("hall", light_lux=12.0))
        assert (status.record(), heard()) == (0, 0)
        status.home()
        assert heard() == 0                              # a read tells nobody
        frames_say(registry, SERIAL, frame_report("hall", showing=False))
        assert (status.record(), heard()) == (1, 1)
    finally:
        listening.close()


def test_since_survives_a_central_restart(registry):
    _wall(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    _status(registry).record()
    registry.clock.advance(7200)
    restarted = _status(registry)                    # nothing of the first is kept in memory
    found = _frame(restarted.home(), "hall")
    assert (found.word, found.since) == (StatusWord.SHOWING, AT)
    assert restarted.record() == 0 and _rows(registry)["hall"]["since"] == AT
    assert len(_events(registry)) == 2


def test_home_composes_between_ticks_and_the_row_follows_at_the_next(registry):
    """Home's word is worked out on read: before the step has kept a change, its `since` is the
    read's own time; once kept, the row's."""
    _wall(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    status = _status(registry)
    status.record()
    on_the_hub(registry, SERIAL, linked=False, at=AT + 10)
    registry.clock.advance(60)
    went = AT + 60
    found = _frame(status.home(), "hall")
    assert (found.word, found.because.row, found.since) == (StatusWord.CANT_TELL, Row.PI_NOT_HEARD, went)
    assert _rows(registry)["hall"]["word"] == "showing"
    assert status.record() == 1
    assert (_rows(registry)["hall"]["word"], _rows(registry)["hall"]["since"]) == ("cant-tell", went)
    registry.clock.advance(60)
    assert _frame(status.home(), "hall").since == went


def test_home_is_one_document_with_a_change_number_and_a_conditional_read(registry):
    _wall(registry)
    _plays(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer " + ADMIN}
        assert client.get(HOME).status_code in (401, 403)
        first = client.get(HOME, headers=headers)
        home = HomeView.model_validate(first.json())
        assert first.status_code == 200 and first.headers["etag"] == f'"{home.change}"'
        assert home.house.word == "all-good" and home.house.problems == ()
        assert [each.kind for each in home.overrides] == [OverrideKind.TAKEOVER]      # the Scene shown now
        (wall,) = home.walls
        assert [place.frame_id for place in wall.frames] == ["hall", "spare"]
        hall, spare = (place.status for place in wall.frames)
        assert (hall.word, hall.because.row, hall.cause_at) == (StatusWord.SHOWING, Row.SHOWING, None)
        assert (spare.word, spare.setup) == (None, SetupStep.NEEDS_A_PI)
        assert wall.frames[0].device_id == device_id_for_serial(SERIAL) and wall.frames[1].device_id is None
        assert [each.surface_id for each in home.now_next] == [wall.surface_id]
        # Unchanged: no body. The tag names the document, so a stale one is answered in full.
        again = client.get(HOME, headers={**headers, "If-None-Match": first.headers["etag"]})
        assert (again.status_code, again.content, again.headers["etag"]) == (304, b"", first.headers["etag"])
        assert client.get(HOME, headers={**headers, "If-None-Match": '"0"'}).status_code == 200
        frames_say(registry, SERIAL, frame_report("hall", showing=False))
        changed = client.get(HOME, headers={**headers, "If-None-Match": first.headers["etag"]})
        after = HomeView.model_validate(changed.json())
        assert changed.status_code == 200 and after.change != home.change
        assert after.house.word == StatusWord.NOT_SHOWING
        assert (after.house.problems, after.house.frames) == ((), ("hall",))
        # What a Frame serves: its word, since when and where the cause is stated, never the cause.
        assert set(changed.json()["walls"][0]["frames"][0]["status"]) == {
            "frame_id", "word", "setup", "since", "because", "progress", "override", "cause_at"}


def test_a_failing_scheduler_step_is_a_house_problem_home_serves_itself(registry):
    _wall(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    home = _status(registry, lambda: (990.0,)).home()
    assert home.house.word == StatusWord.NEEDS_A_LOOK
    assert [(problem.code, problem.since) for problem in home.house.problems] == [(ProblemCode.SCHEDULER_FAILING, 990)]


def test_a_deleted_frames_row_goes_with_it(registry):
    _wall(registry)
    _status(registry).record()
    with registry.db.transaction() as conn:
        conn.execute("DELETE FROM frames WHERE id='spare'")
    assert set(_rows(registry)) == {"hall"}


def test_the_reading_asks_each_owner_for_its_own_fact(registry):
    """One reading through real owners: Show now is a takeover on its Frame and names the Scene
    playing; a Scene whose Photo source does not exist leaves the Frame's plan unfilled and a
    planning issue on it; All off is a power hold on every Frame; a reboot the Node accepted is on
    the way; the Node's reach, its Player's word and its port's connection are what it states."""
    _wall(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="evenings", loop=True, cycle_seconds=60, contributions=(
        Contribution(target="frame:hall", kind="media", source_refs=("library:1",)),)), by="console")
    coordinator.runtime.command("activate", "evenings", "now-1", registry.clock.utc(), by="console")
    assert coordinator.advance().failures == ()
    hold_id = uuid4()
    PgPower(registry.db, times=DatabaseTransactionClock()).all_off(hold_id, by="console")
    device = device_id_for_serial(SERIAL)
    with registry.db.transaction() as conn:      # the ask and its outcome, as central/fleet/pi_reboot.py records them
        ask = {"request_id": "r-1", "reason": "test", "by": "console", "boot": BOOT, "version": None}
        link_action_in(conn, device, Pipe.FLEET, REBOOT_ASKED_ACTION, ask)
        link_action_in(conn, device, Pipe.FLEET, REBOOT_ACTION, {**ask, "delivered": True, "outcome": "accepted"})
    with registry.db.read_snapshot() as conn:
        reading = PgStatusReading(conn, registry.clock.utc(), times=DatabaseTransactionClock(), inventory=registry.inventory_in,
                                  plans=Coordinator(registry.db, registry.clock).frame_plans_in, runtime=RuntimeStore.read_in, failing_steps=lambda: (),
                                  actions=PgWallActions(registry.db, registry.clock))
        assert reading.pis() == {"hall": device}
        assert reading.playing_scenes() == {"hall": "evenings"}
        assert [issue.code for issue in reading.planning()["hall"]] == ["no_eligible_candidates", "source_missing"]
        assert reading.unfilled() == {"hall"} and reading.preparation()["hall"].planned == 0
        takeover = next(each for each in reading.overrides() if each.kind is OverrideKind.TAKEOVER)
        assert (takeover.frame_ids, takeover.name, takeover.until) == (("hall",), "evenings", None)
        hold = next(each for each in reading.overrides() if each.kind is OverrideKind.POWER_HOLD)
        assert (hold.id, hold.frame_ids, hold.power) == (str(hold_id), ("hall", "spare"), Power.OFF)
        power = reading.power()["hall"]
        assert (power.wanted, power.because, power.resting) == (Power.OFF, "hold", False)   # the Pi has not answered
        (on_the_way,) = reading.on_the_way().values()
        assert set(reading.on_the_way()) == {device} and on_the_way == OnTheWay(
            restart_allowed_seconds=NODE_REBOOT_SECONDS, rebooting=True)
        assert reading.hearing()["hall"].reach == "online"
        assert (reading.players(), reading.cables(), reading.dark()) == (
            {"hall": PlayerWord.RUNNING}, {"hall": PortConnection.CONNECTED}, {})
        assert reading.hub() == Hub("reachable") and reading.libraries() == ((), 0)
        frames, _ = facts_of(reading)
        assert frames["hall"].override == hold and frames["hall"].scene_id == "evenings"
    home = _status(registry).home()
    hall = _frame(home, "hall")
    assert (hall.word, hall.because.row, hall.progress.step) == (
        StatusWord.GETTING_READY, Row.ON_THE_WAY, ProgressStep.REBOOTING)
    assert [each.kind for each in home.overrides] == [OverrideKind.POWER_HOLD, OverrideKind.TAKEOVER]
    (now_next,) = home.now_next
    assert (now_next.now.kind, now_next.now.scene_id, now_next.next) == ("show-now", "evenings", None)


def test_a_playing_scenes_connection_that_needs_a_look_is_its_frames_and_alone_the_houses(registry):
    """The photo library's own health, for the connection the Frame's playing Scene reads: Needs a
    look on the Frame, led to Settings; when no connection answers, one house problem instead."""
    _wall(registry)
    frames_say(registry, SERIAL, frame_report("hall"))
    library, times = library_of(registry), ProcessTransactionClock(registry.clock)
    connection = fixture_connection(registry)
    with registry.db.transaction() as conn:
        seed_source(conn, "library", SourceQuery(connection_ref=connection))
    assert library.record_contact(library.begin_contact(connection), ContactRefused(problem=Unreachable()))
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="evenings", loop=True, cycle_seconds=60, contributions=(
        Contribution(target="frame:hall", kind="media", source_refs=("library:1",)),)), by="console")
    coordinator.runtime.command("activate", "evenings", "now-1", registry.clock.utc(), by="console")
    registry.clock.advance(20)
    with registry.db.read_snapshot() as conn:
        reading = PgStatusReading(conn, registry.clock.utc(), times=times, inventory=registry.inventory_in,
                                  plans=Coordinator(registry.db, registry.clock).frame_plans_in, runtime=RuntimeStore.read_in, failing_steps=lambda: (),
                                  actions=PgWallActions(registry.db, registry.clock))
        trouble = SourceTrouble(connection, since=AT)
        assert reading.sources() == {"hall": (trouble,)} and reading.libraries() == ((trouble,), 1)
        frames, house = facts_of(reading)
        composed = frame_status(frames["hall"], house, reading.now)
        assert (composed.status.word, composed.key.problem, composed.status.cause_at) == (
            StatusWord.NEEDS_A_LOOK, ProblemCode.LIBRARY_NEEDS_A_LOOK, LibraryCause())
        told = house_status((composed.status,), house, reading.now, {"hall": "Hall"})
        assert [(problem.code, problem.since, problem.explains) for problem in told.problems] == [
            (ProblemCode.NO_LIBRARY_ANSWERS, AT, ("hall",))]
        assert told.frames == ()
