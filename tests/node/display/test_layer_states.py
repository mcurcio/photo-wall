"""When an HDMI port or a Display is in which state (appliance/display_host/layer_states.py), what is kept
over a restart (port_memory.py), and the two statements gathered from a fake compositor and power
controller (layer_statements.py). The same over a real bus is tests/integration/test_node_bus_ports.py's."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from appliance.display_host.domain import OutputState
from appliance.display_host.handoff_cause import NotHandedOff
from appliance.display_host.layer_statements import KernelPorts, LayerStatements
from appliance.display_host.layer_states import (
    DisplayAnswer,
    DisplayFacts,
    PortFacts,
    PortTimes,
    display_state,
    port_says,
    port_state,
    port_times,
)
from appliance.display_host.port_memory import FilePortMemory, KeptPorts
from contracts.layers import DisplayWord, PortConnection, PortPicture, PortReason
from contracts.node_faults import FIRST_PHOTO_WINDOW_MS as WINDOW
from contracts.node_output import DisplayIdentity, PowerResult
from contracts.node_ports import (
    decode_display_state,
    decode_port_state,
    encode_display_state,
    encode_port_state,
)
from contracts.node_protocol import OutputKey
from contracts.since_clock import SinceClock

PORT, OTHER = "HDMI-A-1", "HDMI-A-2"
IDENTITY = DisplayIdentity("XYM", 5475, "MNN", None)
DARK = PortFacts(PORT, True, (3840, 2160), drawn=False, off=False, not_handed_off=NotHandedOff.NO_FRAME)
DRAWN = replace(DARK, drawn=True, not_handed_off=None)
OFF = replace(DARK, off=True)
UNPLUGGED = replace(DARK, connected=False, picture_size=None, not_handed_off=None)
UNKNOWN = replace(UNPLUGGED, connected=None)
CLOCK = SinceClock(running_ms=lambda: 0, wall_ms=lambda: 0)      # the running clock's 0 is 1970


# -- the port --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("facts", "times"), [
    (DARK, PortTimes(10, 20)),
    (replace(DARK, not_handed_off=NotHandedOff.NO_RUN), PortTimes(10, 20)),     # a changed reason keeps both
    (replace(DARK, not_handed_off=None), PortTimes(10, 20)),
    (DRAWN, PortTimes(10)), (OFF, PortTimes()), (UNPLUGGED, PortTimes()), (UNKNOWN, PortTimes())])
def test_what_keeps_and_what_clears_a_ports_times(facts, times):
    assert port_times(facts, PortTimes(10, 20), 500) == times


def test_a_ports_times_open_at_the_first_sight():
    assert port_times(DARK, PortTimes(), 7) == PortTimes(7, 7)
    assert port_times(DRAWN, PortTimes(), 7) == PortTimes(7)
    assert port_times(DARK, PortTimes(7), 90) == PortTimes(7, 90)


@pytest.mark.parametrize(("facts", "connection", "picture", "why"), [
    (DARK, "connected", "nothing", PortReason.NO_FRAME_PLACED),
    (replace(DARK, not_handed_off=NotHandedOff.NO_RUN), "connected", "nothing", PortReason.NO_PLAYER),
    (replace(DARK, not_handed_off=None), "connected", "nothing", None),
    (DRAWN, "connected", "drawn", None),
    (OFF, "connected", "nothing", PortReason.OFF_ON_PURPOSE),
    (replace(DRAWN, off=True), "connected", "nothing", PortReason.OFF_ON_PURPOSE),     # behind the black curtain
    (UNPLUGGED, "disconnected", "nothing", None),
    (UNKNOWN, "cant_tell", "cant_tell", None)])
def test_a_ports_words_and_its_times_only_once_they_lasted_the_window(facts, connection, picture, why):
    """Mutation probe: state the times at once (`> 0`) -> every healthy start states a port due."""
    times = port_times(facts, PortTimes(), 1000)
    for now, lasted in ((1000 + WINDOW - 1, False), (1000 + WINDOW, True)):
        says = port_says(facts, times, now)
        assert (says.connection, says.picture, says.why_nothing) == (connection, picture, why)
        due = 1000 if lasted and times.due_ms is not None else None
        nothing = 1000 if lasted and times.nothing_ms is not None else None
        assert (says.picture_due_since, says.nothing_since) == (due, nothing)
        state = port_state(facts, says, CLOCK)                     # every state is one the contract takes
        assert decode_port_state(encode_port_state(state)) == state
        assert state.picture_size == (facts.picture_size if connection == "connected" else None)
        assert state.picture_due_since == (None if due is None else "1970-01-01T00:00:01Z")


def test_a_port_dark_a_while_after_it_drew_says_since_when_it_is_dark():
    times = port_times(DRAWN, PortTimes(), 0)
    times = port_times(DARK, times, 10 * WINDOW)
    assert port_says(DARK, times, 10 * WINDOW + 1).nothing_since is None
    says = port_says(DARK, times, 11 * WINDOW)
    assert (says.picture_due_since, says.nothing_since) == (0, 10 * WINDOW)


# -- the Display -----------------------------------------------------------------------------------


def display(connected=True, answer=DisplayWord.ON, vain=False, **more):
    return DisplayFacts(PORT, connected, IDENTITY, None if answer is None else DisplayAnswer(answer, 5000), vain,
                        more.get("drops", False), more.get("change"))


@pytest.mark.parametrize(("facts", "word"), [
    (display(), DisplayWord.ON), (display(answer=DisplayWord.OFF), DisplayWord.OFF),
    (display(answer=DisplayWord.ANOTHER_INPUT), DisplayWord.ANOTHER_INPUT),
    (display(vain=True), DisplayWord.NOT_RESPONDING),
    (display(answer=None, vain=True), DisplayWord.CANT_TELL),          # never answered: no fault of its own
    (display(answer=None), DisplayWord.CANT_TELL),
    (display(connected=False), DisplayWord.CANT_TELL), (display(connected=None, vain=True), DisplayWord.CANT_TELL)])
def test_a_displays_word(facts, word):
    state = display_state(facts, CLOCK)
    assert state.state is word and decode_display_state(encode_display_state(state)) == state
    assert state.last_answered == (None if facts.answer is None else "1970-01-01T00:00:05Z")
    assert state.identity == IDENTITY


def test_a_display_carries_its_last_change_and_whether_it_leaves_when_off():
    state = display_state(display(drops=True, change=PowerResult.CONFIRMED), CLOCK)
    assert state.drops_signal_when_off and state.last_power_change is PowerResult.CONFIRMED


# -- what is kept ----------------------------------------------------------------------------------


def test_the_kept_ports_outlive_the_controller(tmp_path):
    memory = FilePortMemory(tmp_path)
    assert memory.load() == KeptPorts()
    kept = KeptPorts({PORT: PortTimes(1, 2), OTHER: PortTimes(3)},
                     frozenset({IDENTITY, DisplayIdentity("SAM", 1, "TV", "x")}))
    memory.save(kept)
    assert FilePortMemory(tmp_path).load() == kept


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"times":{"HDMI-A-1":{"due_ms":"x"}},"drops_signal":[]}',
                                  '{"times":{"HDMI-A-1":{"other":1}},"drops_signal":[]}',
                                  '{"times":{},"drops_signal":[{"x":1}]}'])
def test_a_kept_file_that_does_not_read_is_nothing_known(tmp_path, text):
    (tmp_path / "ports.json").write_text(text)
    assert FilePortMemory(tmp_path).load() == KeptPorts()


def test_a_write_that_fails_goes_on(tmp_path):
    FilePortMemory(tmp_path / "missing").save(KeptPorts())


# -- gathering the facts ---------------------------------------------------------------------------


class Wall:
    """A fake kernel, compositor, power controller and sink around the real `LayerStatements`."""

    def __init__(self, tmp_path, *plugged, ports=(PORT, OTHER)) -> None:
        self.drm, self.saves = tmp_path / "drm", 0
        for port in ports:
            (self.drm / f"card1-{port}").mkdir(parents=True)
            self.plug(port, port in plugged)
        self.now, self.kept = 0, KeptPorts()
        self.dark_ports: set[str] = set()
        self.covered_ports: set[str] = set()
        self.facts: dict[str, DisplayFacts] = {}
        self.started()

    def plug(self, port, connected) -> None:
        (self.drm / f"card1-{port}" / "status").write_text("connected\n" if connected else "disconnected\n")

    def started(self) -> None:
        """The controller starts, with what the last one kept."""
        self.ports, self.displays, self.puts = {}, {}, 0
        self.statements = LayerStatements(
            kernel=KernelPorts(self.drm), displays=self, sink=self, memory=self,
            handoffs=SimpleNamespace(not_handed_off=lambda state: NotHandedOff.NO_RUN if state.connected else None),
            mode=lambda output_id: (1920, 1080), now_ms=lambda: self.now, wall_ms=lambda: self.now)

    # the memory, the power controller, the sink
    def load(self):
        return self.kept

    def save(self, kept):
        self.kept, self.saves = kept, self.saves + 1

    def dark(self, output_id):
        return output_id in self.dark_ports

    def covered(self, output_id):
        return output_id in self.covered_ports

    def display_facts(self, output_id):
        return self.facts.get(output_id, DisplayFacts(output_id, None, None, None, False, False, None))

    def put_port(self, state):
        self.ports[state.output_id] = state

    def put_display(self, state):
        self.displays[state.output_id] = state

    def settle(self, *states):
        return self.statements.settle(states)


def output(port=PORT, *, connected=True, drawn=False):
    key = OutputKey(uuid4(), uuid4(), port, 2, 2)
    return OutputState(key, connected=connected, admitted=object() if drawn else None, holding=drawn)


def test_a_port_with_no_screen_since_the_start_is_disconnected(tmp_path):
    """E-NL-W-3: from the kernel's connector alone; the compositor never announced it."""
    wall = Wall(tmp_path)
    wall.settle()
    assert {name: (state.connection, state.picture) for name, state in wall.ports.items()} == {
        PORT: (PortConnection.DISCONNECTED, PortPicture.NOTHING), OTHER: (PortConnection.DISCONNECTED, PortPicture.NOTHING)}
    assert all(state.state is DisplayWord.CANT_TELL and state.identity is None for state in wall.displays.values())


def test_a_port_the_compositor_has_not_announced_yet_follows_the_kernel(tmp_path):
    wall = Wall(tmp_path, PORT, ports=(PORT,))
    wall.settle()
    assert wall.ports[PORT].connection is PortConnection.CONNECTED and wall.ports[PORT].picture_size is None
    (wall.drm / f"card1-{PORT}" / "status").unlink()
    wall.settle()
    assert wall.ports[PORT].connection is PortConnection.CANT_TELL
    assert list(wall.ports) == [PORT]                       # a connector the board does not have: no statement


def test_the_compositors_word_counts_where_it_has_the_port_and_a_virtual_one_joins(tmp_path):
    wall = Wall(tmp_path, PORT)
    snapshot = wall.settle(output(connected=False), output("Virtual-1", drawn=True))
    assert wall.ports[PORT].connection is PortConnection.DISCONNECTED
    assert wall.ports["Virtual-1"].picture is PortPicture.DRAWN
    assert [entry["output_id"] for entry in snapshot] == [PORT, OTHER, "Virtual-1"]


def test_the_snapshot_says_what_the_statement_says_with_the_running_clocks_times(tmp_path):
    wall = Wall(tmp_path, ports=())
    wall.now = 1000
    wall.settle(output())
    wall.now = 1000 + WINDOW
    assert wall.settle(output()) == [{"output_id": PORT, "connection": "connected", "picture": "nothing",
                                     "why_nothing": "no_player", "due_ms": 1000, "nothing_ms": 1000}]
    assert wall.ports[PORT].nothing_since == wall.ports[PORT].picture_due_since is not None
    wall.dark_ports.add(PORT)
    assert wall.settle(output())[0]["why_nothing"] == "off_on_purpose"


def test_a_picture_under_the_shells_black_is_not_drawn(tmp_path):
    """The black an off put up that an on could not take down: nothing is drawn, and not on purpose."""
    wall = Wall(tmp_path, ports=())
    assert wall.settle(output(drawn=True))[0]["picture"] == "drawn"
    wall.covered_ports.add(PORT)
    (said,) = wall.settle(output(drawn=True))
    assert (said["picture"], said["why_nothing"]) == ("nothing", "no_player")


def test_a_controller_that_starts_again_keeps_the_times_and_writes_only_a_change(tmp_path):
    """A port dark for ten minutes still says its first time after a Weston crash."""
    wall = Wall(tmp_path, PORT, ports=(PORT,))
    wall.now = 1000
    wall.settle(output())
    for wall.now in (2000, 600_000):
        wall.settle(output())
    assert wall.saves == 1
    wall.started()
    wall.settle()                                           # before the compositor announces it
    assert wall.settle(output())[0]["nothing_ms"] == 1000
    wall.settle(output(connected=False))
    assert wall.kept == KeptPorts() and wall.saves == 2


def test_a_display_that_drops_its_signal_is_remembered_by_identity(tmp_path):
    wall = Wall(tmp_path, PORT)
    wall.facts[PORT] = DisplayFacts(PORT, False, IDENTITY, None, False, True, None)
    wall.settle(output(connected=False))
    assert wall.kept.drops_signal == {IDENTITY} and wall.displays[PORT].drops_signal_when_off
