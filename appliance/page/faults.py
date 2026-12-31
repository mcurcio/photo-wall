"""Recent faults: when each fault the Node's layers stated began and ended (decision 0055). Pure. Every
word is a layer's own, from the records of its changes the bus still holds; nothing is stored for this.

What a record can and cannot say:

- The bus keeps records in memory, so the list goes back only as far as its oldest one; it starts over
  with the bus.
- `cant_tell` ends nothing: the program that spoke for the layer stopped, so from then on it is not known.
  Its own stop writes no record, so whether a fault still holds is taken from the layer's statement now.
- A port states no reason for being empty, and an empty port is no fault: a cable counts as pulled when a
  screen that was not off on purpose left it, or when a Frame's port needs one now. A Display that is off,
  or on another input, is not listed at all, since no record says whether it was meant to be.
- A port where Central places no Frame is nobody's trouble (contracts/needs.py): nothing of it is listed.
- The Player's reason for a dark Frame is state alone, with no record: it is listed while it holds.
- When a fault began is the layer's own word where it gives one: "no picture" is stated two minutes late.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum, StrEnum

from appliance.page.statements import Kept, Placed, PortStatements, Statements
from contracts.fault_order import FaultLayer, shown_on_the_wall
from contracts.layers import (
    CANT_TELL,
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerWord,
    PortConnection,
    PortReason,
)
from contracts.needs import cable_need
from contracts.node_output import decode_set_time
from contracts.node_player import PlayerState
from contracts.node_ports import DisplayState, PortState
from contracts.node_state import NodeState
from contracts.port_shows import port_shows


class PortFault(StrEnum):
    """What is listed of a port: its screen left it, or it had no picture for the allowed time."""
    DISCONNECTED = "disconnected"
    NO_PICTURE = "no_picture"


Fault = NodeFault | PlayerWord | PlayerNote | PortFault | DisplayWord


class Now(Enum):
    """How a fault stands now."""
    HOLDS = "holds"
    ENDED = "ended"
    NOT_KNOWN = "not_known"


@dataclass(frozen=True, slots=True)
class PastFault:
    """`output_id`: the port, for a port's or a Display's. `began` None: not known.
    `ended` None with ENDED: not known when."""
    fault: Fault
    output_id: str | None
    began: float | None
    ended: float | None
    now: Now


# The faults one statement holds, each with when it says that began (None: it does not); None: it cannot tell.
_Holds = Mapping[Fault, float | None] | None


def past_faults(stated: Statements) -> tuple[PastFault, ...]:
    """PURE. Each fault in the records, and each that holds now with no record of it: those not over first,
    then the newest start first, each with none last. One that ended before the records are whole is left
    out: another like it may be missing."""
    records = stated.records
    found = [*_layer(records.node, stated.node, _node, None), *_layer(records.player, stated.player, _player, None)]
    for port in stated.ports:
        if port.placed is not Placed.NO:
            output = port.output_id
            found += _port([kept for kept in records.ports if kept.said.output_id == output], port, stated.player)
            found += _layer([kept for kept in records.displays if kept.said.output_id == output], port.display,
                            _display, output)
    cut = records.cut
    kept = (one for one in found if cut is None or one.now is not Now.ENDED or one.ended is None or one.ended >= cut)
    return tuple(sorted(kept, key=lambda one: (one.now is Now.ENDED, one.began is None, -(one.began or 0.0))))


def oldest(stated: Statements) -> float | None:
    """Since when every change is among the records read; None: nothing has been recorded."""
    records = stated.records
    if records.cut is not None:
        return records.cut
    return min((kept[0].at for kept in (records.node, records.player, records.ports, records.displays) if kept),
               default=None)


def _node(said: NodeState) -> _Holds:
    return None if said.wrong == CANT_TELL else dict.fromkeys(said.wrong)


def _player(said: PlayerState) -> _Holds:
    if said.state is PlayerWord.CANT_TELL:
        return None
    holds: dict[Fault, float | None] = dict.fromkeys(said.notes)
    if said.state in (PlayerWord.STOPPED, PlayerWord.NOT_RESPONDING):
        holds[said.state] = _seconds(said.wrong_since)
    elif PlayerNote.OUT_OF_OPEN_FILES in holds:
        holds[PlayerNote.OUT_OF_OPEN_FILES] = _seconds(said.wrong_since)
    return holds


def _display(said: DisplayState) -> _Holds:
    # Can't tell here is most often a display with no way to answer, or none connected: it says nothing.
    if said.state is DisplayWord.CANT_TELL:
        return None
    return {said.state: None} if said.state is DisplayWord.NOT_RESPONDING else {}


def _layer[T](records: Sequence[Kept[T]], current: T | None, holds: Callable[[T], _Holds],
              output: str | None) -> list[PastFault]:
    return _episodes([(kept.at, holds(kept.said)) for kept in records],
                     None if current is None else holds(current), output)


def _port(records: Sequence[Kept[PortState]], port: PortStatements, player: PlayerState | None) -> list[PastFault]:
    held: list[tuple[float, _Holds]] = []
    screen_on = pulled = False         # the last thing said of a screen: it was there and meant to be on; it left
    for kept in records:
        said = kept.said
        if said.connection is PortConnection.CONNECTED:
            screen_on, pulled = said.why_nothing is not PortReason.OFF_ON_PURPOSE, False
        else:
            pulled = pulled or (screen_on and said.connection is PortConnection.DISCONNECTED)
            screen_on = False
        held.append((kept.at, _port_holds(said, pulled)))
    return _episodes(held, _port_now(port, player, pulled), port.output_id)


def _port_holds(said: PortState, pulled: bool) -> _Holds:
    if said.connection is PortConnection.CANT_TELL:
        return None
    if said.connection is PortConnection.DISCONNECTED:
        return {PortFault.DISCONNECTED: None} if pulled else {}
    return {} if said.nothing_since is None else {PortFault.NO_PICTURE: _seconds(said.nothing_since)}


def _port_now(port: PortStatements, player: PlayerState | None, pulled: bool) -> _Holds:
    """What holds on the port now: what its records follow, and what only the state says."""
    said = port.port
    if said is None:
        return None
    needed = port.placed is Placed.YES and port.meant_off is not None and cable_need(
        said.connection, meant_off=port.meant_off,
        drops_signal_when_off=port.display is not None and port.display.drops_signal_when_off) is not None
    holds = _port_holds(said, pulled or needed)
    if holds == {}:
        shown = shown_on_the_wall(port_shows(player, said, port.frame))
        if shown is not None and shown.layer is FaultLayer.FRAME:
            return {PortFault.NO_PICTURE: shown.since}
    return holds


def _seconds(at: str | None) -> float | None:
    return None if at is None else float(decode_set_time(at))


def _episodes(held: Iterable[tuple[float, _Holds]], now: _Holds, output: str | None) -> list[PastFault]:
    """Each fault from the record it is first in to the first later one that can tell and lacks it; then
    each that holds now and no record shows."""
    open_: dict[Fault, PastFault] = {}
    done: list[PastFault] = []
    for at, holds in held:
        if holds is None:
            continue
        for fault in [fault for fault in open_ if fault not in holds]:
            done.append(replace(open_.pop(fault), ended=at, now=Now.ENDED))
        for fault, since in holds.items():
            open_.setdefault(fault, PastFault(fault, output, at if since is None else since, None, Now.HOLDS))
    state = {fault: Now.NOT_KNOWN if now is None else Now.HOLDS if fault in now else Now.ENDED for fault in open_}
    unrecorded = {fault: since for fault, since in (now or {}).items() if fault not in open_}
    return [*done, *(replace(one, now=state[fault]) for fault, one in open_.items()),
            *(PastFault(fault, output, since, None, Now.HOLDS) for fault, since in unrecorded.items())]


__all__ = ["Fault", "Now", "PastFault", "PortFault", "oldest", "past_faults"]
