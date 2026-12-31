"""Who needs a person on Hardware (decision 0038, step 6): which of a Node's stated words call for
one, and how many rows that makes. Pure. It judges no layer: every word is the layer's own as
central/fleet/node_layers.py reads it. Whether a word calls for a person, and how badly, is
contracts/needs.py's (the Pi's own page reads the same rule); what only Central knows is decided here:

- a spare is missed by nobody: Offline, a cable out and its Display count only where a Frame is fed;
- what ends by itself within its time limit is not yet a person's (`request_under_way`: a reboot, a
  restart or an Install);
- `cant_tell` never counts: nobody can be sent to fix what is not known.

Why a Frame has no picture is not here: the Frame's own status says it (central/frame_status/).
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field

from central.fleet.node_layers import NodeLayersView, NodeLayerView, PlayerLayerView, PortLayerView
from contracts.layers import CANT_TELL, NodeFault, PlayerNote, PlayerWord
from contracts.models import Model
from contracts.needs import (
    NODE_SEVERITY,
    NOTE_SEVERITY,
    NeedSeverity,
    cable_need,
    display_need,
    player_need,
)
from contracts.node_state import OutputId

if TYPE_CHECKING:
    from central.fleet.central_layer import CentralLayerView


class NodeNeed(Model):
    layer: Literal["node"] = "node"
    word: Literal["offline"] | NodeFault
    severity: NeedSeverity


class PlayerNeed(Model):
    layer: Literal["player"] = "player"
    word: Literal["stopped", "not_responding"] | PlayerNote
    severity: NeedSeverity


class PortNeed(Model):
    layer: Literal["port"] = "port"
    output_id: OutputId
    word: Literal["disconnected"]
    severity: NeedSeverity


class DisplayNeed(Model):
    layer: Literal["display"] = "display"
    output_id: OutputId
    word: Literal["off", "another_input", "not_responding"]
    severity: NeedSeverity


# One thing a person is needed for: whose word, the word, and how bad.
NeedsYou = Annotated[NodeNeed | PlayerNeed | PortNeed | DisplayNeed, Field(discriminator="layer", title="NeedsYou")]

def needs_you(layers: NodeLayersView, frames_on: Collection[str], *, request_under_way: bool) -> tuple[NeedsYou, ...]:
    """PURE. What a person is needed for on one Node, in the one order of fault, then by port.
    `frames_on`: the ports a Frame is placed on. `request_under_way` hides Offline and the Player's
    Stopped, which a reboot, a restart or an Install brings about by itself, and nothing else."""
    fed = [port for port in layers.ports if port.output_id in frames_on]
    return (*_node(layers.node, bool(frames_on), request_under_way), *_player(layers.player, request_under_way),
            *(need for port in fed for need in _cable(port)), *(need for port in fed for need in _display(port)))


def _node(node: NodeLayerView, feeds_a_frame: bool, request_under_way: bool) -> Iterator[NeedsYou]:
    if node.reach == "offline" and feeds_a_frame and not request_under_way:
        yield NodeNeed(word="offline", severity=NeedSeverity.ALARM)
    for fault in () if node.wrong == CANT_TELL else node.wrong:
        yield NodeNeed(word=fault, severity=NODE_SEVERITY[fault])


def _player(player: PlayerLayerView, request_under_way: bool) -> Iterator[NeedsYou]:
    severity = player_need(player.state)
    if severity is not None and not (player.state is PlayerWord.STOPPED and request_under_way):
        yield PlayerNeed(word=player.state.value, severity=severity)
    for note in player.notes:
        yield PlayerNeed(word=note, severity=NOTE_SEVERITY[note])


def _cable(port: PortLayerView) -> Iterator[NeedsYou]:
    severity = cable_need(port.state, meant_off=port.meant_off,
                          drops_signal_when_off=port.display.drops_signal_when_off)
    if severity is not None:
        yield PortNeed(output_id=port.output_id, word="disconnected", severity=severity)


def _display(port: PortLayerView) -> Iterator[NeedsYou]:
    severity = display_need(port.display.state, meant_off=port.meant_off)
    if severity is not None:
        yield DisplayNeed(output_id=port.output_id, word=port.display.state.value, severity=severity)


class NeedsYouCount(Model):
    """The number on the menu: rows of Hardware that need a person, and the worst of them."""
    count: int = Field(ge=0)
    severity: NeedSeverity | None            # None exactly when 0


def needs_you_count(nodes: Iterable[Sequence[NeedsYou]], central: CentralLayerView) -> NeedsYouCount:
    """PURE. One per Node with any need, whatever it has (one visit), plus one for Central if any of its
    faults has a severity."""
    rows = [[need.severity for need in needs] for needs in nodes]
    rows.append([fault.severity for fault in central.faults if fault.severity is not None])
    needy = [row for row in rows if row]
    worst = None
    if needy:
        worst = NeedSeverity.ALARM if any(NeedSeverity.ALARM in row for row in needy) else NeedSeverity.NOTICE
    return NeedsYouCount(count=len(needy), severity=worst)


__all__ = ["NODE_SEVERITY", "NOTE_SEVERITY", "DisplayNeed", "NeedSeverity", "NeedsYou", "NeedsYouCount", "NodeNeed", "PlayerNeed",
           "PortNeed", "needs_you", "needs_you_count"]
