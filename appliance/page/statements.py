"""What the Node's layers state, as the Pi's own page reads it (decision 0055): where each statement is
kept on the Node's bus, and one reading of them decoded. It judges nothing. A statement not made, or one
its contract refuses, is None: its layer reads Can't tell.

Whether a Frame is placed on a port (`Placed`) is the display line's desired Output document, which
Central writes. The bus starts empty and only Central writes that document again, so after a restart of
the bus with Central away it is UNKNOWN, never "no Frame".
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Final

from contracts.node_names import NODE_NAMES_KEY, NodeNames, decode_node_names
from contracts.node_output import (
    OUTPUT_IDS,
    OutputDocument,
    OutputReport,
    Power,
    decode_output_document,
    decode_output_report,
    output_document_key,
    output_report_key,
)
from contracts.node_player import (
    APPS_LINE,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    PlayerState,
    decode_player_state,
)
from contracts.node_ports import (
    DISPLAY_RECORD,
    PORT_RECORD,
    DisplayState,
    PortState,
    decode_display_state,
    decode_port_state,
    display_state_key,
    port_state_key,
)
from contracts.node_power import POWER_SETUP_KEY, PowerSetup, decode_held_setup
from contracts.node_press import (
    POWER_PRESS_KEY,
    PowerPress,
    decode_press_terms,
    decode_stated_press,
)
from contracts.node_state import (
    FRAMES_KEY,
    HOST_LINE,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    PLAYER_LINE,
    FrameReport,
    NodeState,
    decode_frame_reports,
    decode_node_state,
)
from nodeapi.stored import (
    Address,
    History,
    StoredRead,
    desired_address,
    record_address,
    state_address,
)

log = logging.getLogger(__name__)

DISPLAY_LINE: Final = "display"                    # contracts.node_link.STORE_LINES
_NODE: Final = state_address(HOST_LINE, HOST_NODE_KEY)
_PLAYER: Final = state_address(APPS_LINE, PLAYER_STATE_KEY)
_FRAMES: Final = state_address(PLAYER_LINE, FRAMES_KEY)
_PORTS: Final = {output: state_address(DISPLAY_LINE, port_state_key(output)) for output in OUTPUT_IDS}
_DISPLAYS: Final = {output: state_address(DISPLAY_LINE, display_state_key(output)) for output in OUTPUT_IDS}
_REPORTS: Final = {output: state_address(DISPLAY_LINE, output_report_key(output)) for output in OUTPUT_IDS}
_DOCUMENTS: Final = {output: desired_address(DISPLAY_LINE, output_document_key(output)) for output in OUTPUT_IDS}
_NODE_RECORDS: Final = record_address(HOST_LINE, HOST_NODE_RECORD)
_PLAYER_RECORDS: Final = record_address(APPS_LINE, PLAYER_STATE_RECORD)
_PORT_RECORDS: Final = record_address(DISPLAY_LINE, PORT_RECORD)
_DISPLAY_RECORDS: Final = record_address(DISPLAY_LINE, DISPLAY_RECORD)

_SETUP: Final = state_address(DISPLAY_LINE, POWER_SETUP_KEY)
_PRESS: Final = state_address(DISPLAY_LINE, POWER_PRESS_KEY)
_TERMS: Final = desired_address(DISPLAY_LINE, POWER_PRESS_KEY)
_NAMES: Final = desired_address(DISPLAY_LINE, NODE_NAMES_KEY)

LATEST: Final[tuple[Address, ...]] = (_NODE, _PLAYER, _FRAMES, *_PORTS.values(), *_DISPLAYS.values(),
                                      *_REPORTS.values(), *_DOCUMENTS.values(), _SETUP, _PRESS, _TERMS, _NAMES)
HISTORY: Final[tuple[Address, ...]] = (_NODE_RECORDS, _PLAYER_RECORDS, _PORT_RECORDS, _DISPLAY_RECORDS)


class Placed(Enum):
    """Whether Central places a Frame on the port, as far as this Pi has been told."""
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class PortStatements:
    """What is stated of one HDMI port. `meant_off`: the power in force there is off (None: nothing is in
    force, or not stated). `frame_id`: the Frame Central places there (None: none, or not told). `frame`: the Player's report of the Frame as it is placed now."""
    output_id: str
    port: PortState | None
    display: DisplayState | None
    placed: Placed
    frame_id: str | None
    meant_off: bool | None
    frame: FrameReport | None


@dataclass(frozen=True, slots=True)
class Kept[T]:
    """One record, and when the bus stored it on the Node's clock."""
    at: float
    said: T


@dataclass(frozen=True, slots=True)
class Records:
    """Each layer's changes the bus still holds, oldest first. `cut`: when the read history of a layer
    that is not whole begins, the latest of them (None: all are whole); before it a change may be missing."""
    node: tuple[Kept[NodeState], ...] = ()
    player: tuple[Kept[PlayerState], ...] = ()
    ports: tuple[Kept[PortState], ...] = ()
    displays: tuple[Kept[DisplayState], ...] = ()
    cut: float | None = None


@dataclass(frozen=True, slots=True)
class PowerStatements:
    """What the Pi's own times are worked out from: Central's setup, and the press on this page that Central
    has not taken up yet (None: none)."""
    setup: PowerSetup
    press: PowerPress | None


@dataclass(frozen=True, slots=True)
class Statements:
    """`power` None: this Pi takes no press now (contracts/node_press.py). `names` None: this Pi was not told
    what it and its Frames are called."""
    node: NodeState | None
    player: PlayerState | None
    ports: tuple[PortStatements, ...]      # each port the Node states anything of, in port order
    records: Records
    power: PowerStatements | None = None
    names: NodeNames | None = None


def statements(read: StoredRead) -> Statements:
    """PURE. One reading (nodeapi.stored `read_stored` of LATEST and HISTORY), decoded."""
    reports = _said(read, _FRAMES, decode_frame_reports)
    frames = {} if reports is None else {frame.output_id: frame for frame in reports.frames}
    return Statements(
        node=_said(read, _NODE, decode_node_state), player=_said(read, _PLAYER, decode_player_state),
        ports=tuple(port for output in OUTPUT_IDS if (port := _port(read, output, frames.get(output))) is not None),
        records=Records(_kept(read, _NODE_RECORDS, decode_node_state), _kept(read, _PLAYER_RECORDS, decode_player_state),
                        _kept(read, _PORT_RECORDS, decode_port_state), _kept(read, _DISPLAY_RECORDS, decode_display_state),
                        cut=max((kept.records[0].at for kept in read.history.values() if not kept.whole), default=None)),
        power=_power(read), names=_said(read, _NAMES, decode_node_names))


def _power(read: StoredRead) -> PowerStatements | None:
    setup = _said(read, _SETUP, decode_held_setup)
    if setup is None or _PRESS not in read.latest:
        return None
    if _TERMS in read.latest and _said(read, _TERMS, decode_press_terms) is None:
        return None                            # a newer Central's, which the display program cannot read either
    return PowerStatements(setup, _said(read, _PRESS, decode_stated_press))


def _port(read: StoredRead, output: str, frame: FrameReport | None) -> PortStatements | None:
    port, display = _said(read, _PORTS[output], decode_port_state), _said(read, _DISPLAYS[output], decode_display_state)
    if port is None and display is None:
        return None
    document = _said(read, _DOCUMENTS[output], decode_output_document)
    return PortStatements(output, port, display, _placed(document), _placed_frame(document),
                          _meant_off(_said(read, _REPORTS[output], decode_output_report)),
                          _current(frame, document))


def _placed(document: OutputDocument | None) -> Placed:
    if document is None:
        return Placed.UNKNOWN
    return Placed.NO if document.binding is None else Placed.YES


def _placed_frame(document: OutputDocument | None) -> str | None:
    return None if document is None or document.binding is None else document.binding.frame_id


def _meant_off(report: OutputReport | None) -> bool | None:
    if report is None or report.in_force is None or report.in_force.power is None:
        return None
    return report.in_force.power is Power.OFF


def _current(frame: FrameReport | None, document: OutputDocument | None) -> FrameReport | None:
    """The report counts only for the Frame as it is placed now (contracts/node_state.py); with no
    document, nothing newer than the report is known here."""
    if frame is None or document is None:
        return frame
    binding = document.binding
    same = binding is not None and (binding.frame_id, binding.generation) == (frame.frame_id, frame.generation)
    return frame if same else None


def _said[T](read: StoredRead, address: Address, decode: Callable[[bytes], T]) -> T | None:
    stored = read.latest.get(address)
    return None if stored is None else _decoded(address, stored.data, decode)


def _kept[T](read: StoredRead, address: Address, decode: Callable[[bytes], T]) -> tuple[Kept[T], ...]:
    found = ((stored.at, _decoded(address, stored.data, decode)) for stored in read.history.get(address, History()).records)
    return tuple(Kept(at, said) for at, said in found if said is not None)


def _decoded[T](address: Address, raw: bytes, decode: Callable[[bytes], T]) -> T | None:
    try:
        return decode(raw)
    except ValueError as error:
        log.warning("%s does not decode: %s", address.subject, error)
        return None


__all__ = ["DISPLAY_LINE", "HISTORY", "LATEST", "Kept", "Placed", "PortStatements", "PowerStatements", "Records", "Statements", "statements"]
