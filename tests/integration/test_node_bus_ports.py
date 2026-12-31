"""The HDMI ports' and the Displays' statements on a Node's real bus (decision 0038, step 5; acceptance 1
to 3 and 5 of the slice): the display controller's real session, sink, port rules, handoff causes and power
controller over a fake compositor and a fake display, on one clock.

The unit's stop step itself runs under PID1 (tests/test_node_pid1.py); what each rule decides is
tests/node/display/test_layer_states.py's."""
from __future__ import annotations

import asyncio
from uuid import uuid4

import nats.errors
from integration.bus_servers import hub_server, local, node_server, until
from nats.js.errors import NotFoundError
from node.display.test_display_answers import Port, Screen
from node.display.test_display_handoff import Shell
from node.display.test_display_power_methods import document, timetable
from node.player_statement import statement

from appliance.display_host.bus import BusLayerSink, display_session
from appliance.display_host.domain import OutputState
from appliance.display_host.handoff import AppRun, Handoffs
from appliance.display_host.last_word import write_last_word
from appliance.display_host.layer_statements import KernelPorts, LayerStatements
from appliance.display_host.port_memory import FilePortMemory
from appliance.health.cards import CardChooser
from appliance.kernel.app_facts import player_stated
from appliance.page.statements import HISTORY, LATEST, statements
from contracts.layers import DisplayWord, PortConnection, PortPicture, PortReason
from contracts.node_faults import FAULTS
from contracts.node_faults import FIRST_PHOTO_WINDOW_MS as WINDOW
from contracts.node_output import OutputBinding, Power, PowerResult, encode_set_time
from contracts.node_ports import (
    DisplayState,
    PortState,
    decode_display_state,
    decode_port_state,
    display_state_key,
    port_state_key,
)
from contracts.node_protocol import NodeProcessIdentity, OutputKey
from nodeapi.stored import read_stored

SERIAL = "serial-a"
PORT, EMPTY = "HDMI-A-1", "HDMI-A-2"
WALL_AT_0 = 1_791_842_400_000
SIZE = (3840, 2160)
BOUND = OutputBinding("kitchen", 3, 5)
RUN = AppRun(NodeProcessIdentity(396, 31751781, uuid4()), 1)


def at(ms: int) -> str:
    return encode_set_time((WALL_AT_0 + ms) // 1000)


class Controller:
    """The display controller's statements over its fakes: `pass_` is its main loop's. `world` (the
    display, the power controller and the kernel's connectors) outlives it; what it keeps itself does
    not, but for its files."""

    def __init__(self, tmp_path, url: str, world: Port) -> None:
        self.world, self.handoffs = world, Handoffs(Shell())
        self.session = display_session("digest", url=url)
        self.statements = LayerStatements(
            kernel=KernelPorts(tmp_path / "drm"), displays=world.controller, handoffs=self.handoffs,
            mode=lambda output_id: SIZE, sink=BusLayerSink(self.session), memory=FilePortMemory(tmp_path),
            now_ms=lambda: self.now_ms, wall_ms=lambda: WALL_AT_0 + self.now_ms)
        self.session.start()

    @property
    def now_ms(self) -> int:
        return int(self.world.now * 1000)

    def pass_(self, *, connected=True, drawn=False, after_ms=0) -> list[dict]:
        self.world.now += after_ms / 1000
        state = OutputState(OutputKey(uuid4(), uuid4(), PORT, 2, 2), connected=connected,
                            admitted=object() if drawn else None, holding=drawn)
        return self.statements.settle((state,))


async def held(node, output_id: str = PORT) -> tuple[PortState, DisplayState] | None:
    """Both statements as the bus holds them now; None when it holds neither."""
    try:
        program = await local(node)
    except (OSError, nats.errors.Error, asyncio.TimeoutError):
        return None
    try:
        bucket = await program.jetstream().key_value("state_display")
        return (decode_port_state((await bucket.get(port_state_key(output_id))).value),
                decode_display_state((await bucket.get(display_state_key(output_id))).value))
    except (NotFoundError, nats.errors.Error):
        return None
    finally:
        await program.close()


def reads(node, output_id: str = PORT, **expected) -> tuple[PortState, DisplayState]:
    """The two statements once every field named reads as `expected` (either statement's)."""
    async def said():
        found = await held(node, output_id)
        if found is None:
            return None
        fields = found[1].model_dump() | found[0].model_dump()
        return found if all(fields[name] == value for name, value in expected.items()) else None
    return asyncio.run(until(said, 15, f"{output_id} states {expected}"))


def port(connection=PortConnection.CONNECTED, picture=PortPicture.NOTHING, why=None, due=None, nothing=None,
         size=SIZE) -> PortState:
    return PortState(output_id=PORT, connection=connection, picture_size=size, picture=picture, why_nothing=why,
                     picture_due_since=due, nothing_since=nothing)


def test_the_two_statements_follow_the_port_and_survive_the_bus_and_the_controller(tmp_path):
    for name, status in ((PORT, "connected"), (EMPTY, "disconnected")):
        (tmp_path / "drm" / f"card1-{name}").mkdir(parents=True)
        (tmp_path / "drm" / f"card1-{name}" / "status").write_text(status + "\n")
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))    # its hub is never started
    node.start()
    world, again = Port(Screen()), None                                    # plugged, at 50 s of its clock
    identity = world.facts.identity
    controller = Controller(tmp_path, node.client_url, world)
    try:
        # Plugged, nothing asked of it yet, no Frame placed; and a port never plugged into, from the
        # kernel's connector alone.
        controller.pass_()
        assert reads(node, why_nothing=PortReason.NO_FRAME_PLACED) == (
            port(why=PortReason.NO_FRAME_PLACED),
            DisplayState(output_id=PORT, state=DisplayWord.CANT_TELL, last_answered=None, identity=identity,
                         drops_signal_when_off=False, last_power_change=None))
        never = reads(node, EMPTY, connection=PortConnection.DISCONNECTED)
        assert (never[0].picture, never[1].state, never[1].identity) == (PortPicture.NOTHING, DisplayWord.CANT_TELL, None)

        # A Frame is placed, and the display answers the look that follows it.
        controller.handoffs.document(PORT, BOUND)
        world.look(document(1, power=timetable()))
        controller.pass_()
        stated, display = reads(node, why_nothing=PortReason.NO_PLAYER)
        assert stated == port(why=PortReason.NO_PLAYER)
        assert (display.state, display.last_answered, display.last_power_change) == (
            DisplayWord.ON, at(50_000), PowerResult.CONFIRMED)

        # The Player is slow to start: both times stand from when the screen was plugged in, and then it draws.
        controller.pass_(after_ms=WINDOW)
        assert reads(node, nothing_since=at(50_000))[0] == port(why=PortReason.NO_PLAYER, due=at(50_000), nothing=at(50_000))
        controller.handoffs.run(RUN)
        controller.pass_(drawn=True, after_ms=1000)
        assert reads(node, picture=PortPicture.DRAWN)[0] == port(picture=PortPicture.DRAWN, due=at(50_000))

        # Each change was also one record, in order (decision 0048 reads them): of this port, and of its Display.
        kept = statements(asyncio.run(read_stored(LATEST, HISTORY, url=node.client_url, timeout=5))).records
        said = [one.said for one in kept.ports if one.said.output_id == PORT]
        assert [(one.why_nothing, one.picture, one.nothing_since) for one in said] == [
            (PortReason.NO_FRAME_PLACED, PortPicture.NOTHING, None), (PortReason.NO_PLAYER, PortPicture.NOTHING, None),
            (PortReason.NO_PLAYER, PortPicture.NOTHING, at(50_000)), (None, PortPicture.DRAWN, None)]
        assert [one.said.state for one in kept.displays if one.said.output_id == PORT] == [DisplayWord.CANT_TELL, DisplayWord.ON]

        # The bus starts again, empty: what is true now is stated again with no change.
        node.crash()
        node.start()
        assert reads(node, picture=PortPicture.DRAWN)[0] == port(picture=PortPicture.DRAWN, due=at(50_000))

        # The photos stop. Ten minutes later the controller is killed, its stop step speaks, and the next one
        # goes on with the first time.
        dark = controller.now_ms + 1000
        controller.pass_(after_ms=1000)
        controller.pass_(after_ms=600_000)
        reads(node, nothing_since=at(dark))
        controller.session.stop()
        assert write_last_word(url=node.client_url) is True
        assert asyncio.run(held(node)) == (
            port(PortConnection.CANT_TELL, PortPicture.CANT_TELL, size=None),
            display.model_copy(update={"state": DisplayWord.CANT_TELL}))
        assert asyncio.run(held(node, EMPTY))[0].connection is PortConnection.CANT_TELL
        again = Controller(tmp_path, node.client_url, world)
        again.handoffs.document(PORT, BOUND)
        again.handoffs.run(RUN)
        again.pass_(after_ms=5000)
        assert reads(node, connection=PortConnection.CONNECTED)[0] == port(due=at(50_000), nothing=at(dark))
        assert reads(node, EMPTY, connection=PortConnection.DISCONNECTED)

        # The card reads the same words with the bus stopped.
        def card():
            chooser = CardChooser(FAULTS)
            chooser.player(player_stated(statement("running", frames=[
                {"output": PORT, "reason": "no_photo_for_it", "since_ms": dark}])))
            chooser.ports(again.pass_())
            return chooser.cards()[PORT]

        with_bus = card()
        assert (with_bus.code, with_bus.since) == ("frame_no_content", dark)
        node.crash()
        assert card() == with_bus
        node.start()

        # Off on purpose; the display then leaves the port, and is known to.
        world.look(document(2, power=timetable(Power.OFF)))
        again.pass_()
        stated, display = reads(node, why_nothing=PortReason.OFF_ON_PURPOSE)
        assert stated == port(why=PortReason.OFF_ON_PURPOSE)
        assert (display.state, display.last_power_change, display.drops_signal_when_off) == (
            DisplayWord.OFF, PowerResult.CONFIRMED, False)
        world.plug(False)
        again.pass_(connected=False)
        stated, display = reads(node, connection=PortConnection.DISCONNECTED)
        assert stated == port(PortConnection.DISCONNECTED, size=None)
        assert (display.state, display.identity, display.drops_signal_when_off) == (DisplayWord.CANT_TELL, identity, True)
    finally:
        controller.session.stop()
        if again is not None:
            again.session.stop()
        node.stop()
