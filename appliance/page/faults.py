"""Recent faults: when each fault the Node's layers stated began and ended (decision 0048). Pure. Every
word is a layer's own, from the records of its changes the bus still holds; nothing is stored for this.

What a record can and cannot say:

- The bus keeps records in memory, so the list goes back only as far as its oldest one; it starts over
  with the bus.
- `cant_tell` ends nothing: the program that spoke for the layer stopped, so from then on it is not known.
  Its own stop writes no record, so whether a fault still holds is taken from the layer's statement now.
- A port states no reason for being empty, and an empty port is no fault: a cable counts as pulled only
  when a screen that was not off on purpose left it. A Display that is off, or on another input, is not
  listed at all, since no record says whether it was meant to be.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from enum import Enum, StrEnum
from typing import Final

from appliance.page.statements import Kept, PortStatements, Statements
from contracts.layers import (
    CANT_TELL,
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerWord,
    PortConnection,
    PortReason,
)
from contracts.node_player import PlayerState
from contracts.node_ports import DisplayState, PortState
from contracts.node_state import NodeState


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
    """`output_id`: the port, for a port's or a Display's. `began` None: before the oldest record.
    `ended` None with ENDED: not known when."""
    fault: Fault
    output_id: str | None
    began: float | None
    ended: float | None
    now: Now


# The faults one statement holds; None: it cannot tell.
_Holds = frozenset[Fault] | None
_NONE: Final[frozenset[Fault]] = frozenset()


def past_faults(stated: Statements) -> tuple[PastFault, ...]:
    """PURE. Each fault in the records, and each that holds now with no record of its start; the newest
    start first, those with none last."""
    records = stated.records
    found = [*_layer(records.node, stated.node, _node, None), *_layer(records.player, stated.player, _player, None)]
    ports: dict[str, PortStatements] = {port.output_id: port for port in stated.ports}
    for output in ports:
        found += _port(tuple(kept for kept in records.ports if kept.said.output_id == output), ports[output].port, output)
        found += _layer(tuple(kept for kept in records.displays if kept.said.output_id == output),
                        ports[output].display, _display, output)
    return tuple(sorted(found, key=lambda one: (one.began is None, -(one.began or 0.0))))


def oldest(stated: Statements) -> float | None:
    """When the oldest record read was stored; None: there is none."""
    records = stated.records
    return min((kept[0].at for kept in (records.node, records.player, records.ports, records.displays) if kept),
               default=None)


def _node(said: NodeState) -> _Holds:
    return None if said.wrong == CANT_TELL else frozenset(said.wrong)


def _player(said: PlayerState) -> _Holds:
    if said.state is PlayerWord.CANT_TELL:
        return None
    word: tuple[Fault, ...] = (said.state,) if said.state in (PlayerWord.STOPPED, PlayerWord.NOT_RESPONDING) else ()
    return frozenset((*word, *said.notes))


def _display(said: DisplayState) -> _Holds:
    # Can't tell here is most often a display with no way to answer, or none connected: it says nothing.
    if said.state is DisplayWord.CANT_TELL:
        return None
    return frozenset((said.state,)) if said.state is DisplayWord.NOT_RESPONDING else _NONE


def _layer[T](records: Sequence[Kept[T]], current: T | None, holds: Callable[[T], _Holds],
                        output: str | None) -> Iterator[PastFault]:
    yield from _episodes([(kept.at, holds(kept.said)) for kept in records],
                         None if current is None else holds(current), output)


def _port(records: Sequence[Kept[PortState]], current: PortState | None, output: str) -> Iterator[PastFault]:
    held: list[tuple[float, _Holds]] = []
    screen_on = pulled = False         # the last thing said of a screen: it was there and meant to be on; it left
    for kept in records:
        said = kept.said
        if said.connection is PortConnection.CONNECTED:
            screen_on, pulled = said.why_nothing is not PortReason.OFF_ON_PURPOSE, False
        elif said.connection is PortConnection.DISCONNECTED:
            screen_on, pulled = False, pulled or screen_on
        else:
            screen_on = pulled = False
        held.append((kept.at, _port_holds(said, pulled)))
    yield from _episodes(held, None if current is None else _port_holds(current, pulled), output)


def _port_holds(said: PortState, pulled: bool) -> _Holds:
    if said.connection is PortConnection.CANT_TELL:
        return None
    if said.connection is PortConnection.DISCONNECTED:
        return frozenset((PortFault.DISCONNECTED,)) if pulled else _NONE
    return _NONE if said.nothing_since is None else frozenset((PortFault.NO_PICTURE,))


def _episodes(held: Iterable[tuple[float, _Holds]], now: _Holds, output: str | None) -> list[PastFault]:
    """Each fault from the record it is first in to the first later one that can tell and lacks it; then
    each that holds now and no record shows beginning."""
    open_: dict[Fault, PastFault] = {}
    done: list[PastFault] = []
    for at, holds in held:
        if holds is None:
            continue
        for fault in [fault for fault in open_ if fault not in holds]:
            done.append(replace(open_.pop(fault), ended=at, now=Now.ENDED))
        for fault in holds:
            open_.setdefault(fault, PastFault(fault, output, at, None, Now.HOLDS))
    state = {fault: Now.NOT_KNOWN if now is None else Now.HOLDS if fault in now else Now.ENDED for fault in open_}
    unrecorded = sorted((now or _NONE) - open_.keys())
    return [*done, *(replace(one, now=state[fault]) for fault, one in open_.items()),
            *(PastFault(fault, output, None, None, Now.HOLDS) for fault in unrecorded)]


__all__ = ["Fault", "Now", "PastFault", "PortFault", "oldest", "past_faults"]
