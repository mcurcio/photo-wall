"""What a Node's bus holds, for the Pi's own page (decision 0055): one reading built from the layers'
statements with no bus (`Node.read`), and the same statements put on a real one (`Node.put_on`)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Final

from integration.bus_servers import local

from appliance.apps.bus import APPS_SLICE
from appliance.display_host.bus import DISPLAY_SLICE
from appliance.host.bus import HOST_SLICE
from contracts.node_names import NODE_NAMES_KEY, FedFrameName, NodeNames, encode_node_names
from contracts.node_output import (
    BEST_DETECTED,
    Darkness,
    InForce,
    InForceKind,
    OutputBinding,
    OutputDocument,
    OutputPower,
    OutputReport,
    Power,
    encode_output_document,
    encode_output_report,
    output_document_key,
    output_report_key,
)
from contracts.node_player import (
    APPS_LINE,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    PlayerState,
    encode_player_state,
)
from contracts.node_ports import (
    DISPLAY_RECORD,
    PORT_RECORD,
    DisplayState,
    PortState,
    display_state_key,
    encode_display_state,
    encode_port_state,
    port_state_key,
)
from contracts.node_power import POWER_SETUP_KEY, PowerSetup, encode_power_setup
from contracts.node_press import POWER_PRESS_KEY, PowerPress, encode_stated_press
from contracts.node_state import (
    FRAMES_KEY,
    HOST_LINE,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    PLAYER_LINE,
    FrameReport,
    FrameReports,
    NodeState,
    encode_frame_reports,
    encode_node_state,
)
from nodeapi.buffers import declare
from nodeapi.stored import (
    Address,
    History,
    Stored,
    StoredRead,
    desired_address,
    record_address,
    state_address,
)
from player.player_line import player_slice
from support.node_statements import node_state, player_state, port_state

if TYPE_CHECKING:
    from integration.bus_servers import BusServer

SERIAL: Final = "10000000a628d0c1"
BOUND: Final = OutputBinding("kitchen", 1, 1)
NOW: Final = 1_795_000_000.0


class Node:
    """The Node's bus as its layers fill it. Each `says` puts a statement as its layer does: the state,
    and one record at `at` (seconds before NOW) where the layer writes records; `record` False for one
    the buffer no longer holds."""

    def __init__(self) -> None:
        self.latest: dict[Address, Stored] = {}
        self.history: dict[Address, list[Stored]] = {}
        self.cut: set[Address] = set()          # the histories read only in part

    def says(self, state: NodeState | PlayerState | PortState | DisplayState, ago: float = 600, *, record: bool = True) -> Node:
        address, log, data = _statement(state)
        stored = Stored(data, NOW - ago)
        self.latest[address] = stored
        if record:
            self.history.setdefault(log, []).append(stored)
        return self

    def reads_in_part(self, state: NodeState | PlayerState | PortState | DisplayState) -> Node:
        """The layer of `state` has more changes behind those here than one reading goes back."""
        self.cut.add(_statement(state)[1])
        return self

    def frames(self, *reports: FrameReport) -> Node:
        self.latest[state_address(PLAYER_LINE, FRAMES_KEY)] = Stored(encode_frame_reports(FrameReports(frames=reports)), NOW)
        return self

    def placed(self, output_id: str = "HDMI-A-1", binding: OutputBinding | None = BOUND) -> Node:
        """Central's word on the port: the Frame placed there, or none."""
        document = OutputDocument(output_id, 1, OutputPower(Power.ON, (), "2026-12-31T00:00:00Z", Darkness.DISPLAY_OFF, None), BEST_DETECTED,
                                  switch_input_on_power_on=False, never_off_on_other_input=False, turn=0, binding=binding)
        self.latest[desired_address("display", output_document_key(output_id))] = Stored(encode_output_document(document), NOW)
        return self

    def meant(self, power: Power, output_id: str = "HDMI-A-1") -> Node:
        """The power in force on the port, as the display controller reports it."""
        self.latest[state_address("display", output_report_key(output_id))] = Stored(
            encode_output_report(OutputReport(
                output_id, True, None, (), (), None, None, None, InForce(InForceKind.TIMETABLE, power, None, None, None),
                None)), NOW)
        return self

    def powered(self, setup: PowerSetup, press: PowerPress | None = None) -> Node:
        """The setup the Pi holds, and the press on its page that Central has not taken up."""
        for key, data in ((POWER_SETUP_KEY, encode_power_setup(setup)), (POWER_PRESS_KEY, encode_stated_press(press))):
            self.latest[state_address("display", key)] = Stored(data, NOW)
        return self

    def named(self, node: str, frame: str | None = None, output_id: str = "HDMI-A-1") -> Node:
        """What Central says the Node, and the Frame on a port, are called."""
        self.latest[desired_address("display", NODE_NAMES_KEY)] = Stored(encode_node_names(NodeNames(
            node=node, frames=() if frame is None else (FedFrameName(output_id=output_id, name=frame),))), NOW)
        return self

    def read(self) -> StoredRead:
        return StoredRead(self.latest, {address: History(tuple(sorted(kept, key=lambda one: one.at)), address not in self.cut)
                                        for address, kept in self.history.items()})

    async def put_on(self, bus: BusServer) -> None:
        """The same on a real bus, records first, each stored now."""
        client = await local(bus)
        try:
            jetstream = client.jetstream()
            for slice_ in (APPS_SLICE, HOST_SLICE, DISPLAY_SLICE, player_slice()):
                for config in slice_.buffers:
                    await declare(jetstream, config)
            kept = [(one.at, address, one.data) for address, records in self.history.items() for one in records]
            for _at, address, data in sorted(kept, key=lambda one: one[0]):
                await jetstream.publish(address.subject, data, stream=address.stream)
            for address, stored in self.latest.items():
                await jetstream.publish(address.subject, stored.data, stream=address.stream)
        finally:
            await client.close()


def well() -> Node:
    """A Node whose one Frame's picture is on its screen, and nothing wrong."""
    return Node().says(node_state(SERIAL)).says(player_state()).says(port_state()).placed().meant(Power.ON)


def _statement(state: NodeState | PlayerState | PortState | DisplayState) -> tuple[Address, Address, bytes]:
    if isinstance(state, NodeState):
        return state_address(HOST_LINE, HOST_NODE_KEY), record_address(HOST_LINE, HOST_NODE_RECORD), encode_node_state(state)
    if isinstance(state, PlayerState):
        return state_address(APPS_LINE, PLAYER_STATE_KEY), record_address(APPS_LINE, PLAYER_STATE_RECORD), \
            encode_player_state(state)
    if isinstance(state, PortState):
        return state_address("display", port_state_key(state.output_id)), record_address("display", PORT_RECORD), \
            encode_port_state(state)
    return state_address("display", display_state_key(state.output_id)), record_address("display", DISPLAY_RECORD), \
        encode_display_state(state)
