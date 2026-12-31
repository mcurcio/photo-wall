"""What is wrong now, as problems (decision 0050): the look the watch judges by. Pure, and it judges no
layer: a Node's and Central's alarms are central/fleet/needs_you.py's and central_layer.py's, a Frame's
word is its kept one (central/frame_status/). It adds only what those three cannot say:

- **What an absent need means** (`_otherwise`). `needs_you` answers nothing alike for a healthy layer, one
  nobody can read, one off on purpose and one that is gone. Only the first may end a problem.
- **Which alarm explains a Frame** (`_EXPLAINS`): one of the very part that keeps the Frame's picture away,
  never just any alarm of its Node. A hot Node does not explain a photo that never arrived.
- **Whether the Frames' words count**: only while this process's `status` step keeps them.
"""
from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from central.fleet.central_layer import CentralFaultCode, CentralLayerView, CentralWord
from central.fleet.fleet_look import FleetLook, NodeLook
from central.fleet.needs_you import NeedSeverity, NeedsYou
from central.fleet.problem_words import central_words, frame_words, node_words, went_back_words
from central.frame_status.model import ProblemCode, Row, StatusWord
from central.problems.model import Finding, Look, ProblemKey, ProblemLayer, Verdict
from central.scheduler import JobName, SchedulerFacts, SchedulerStatus
from contracts.layers import CANT_TELL, DisplayWord, PlayerWord, PortConnection

CENTRAL: Final = "central"        # the one subject of Central's own problems
WENT_BACK: Final = "went_back"    # a Node Central put back to an earlier version (decision 0053)
PICTURE: Final = "no-picture"     # a Frame's one problem, whatever keeps its picture away


@dataclass(frozen=True, slots=True)
class FrameSeen:
    """A Frame's kept status, and where Central placed it (None: nowhere)."""
    frame_id: str
    name: str
    word: StatusWord | None
    row: Row
    problem: ProblemCode | None
    device_id: str | None
    output_id: str | None


_PLAYER: Final = frozenset({(ProblemLayer.PLAYER, "stopped"), (ProblemLayer.PLAYER, "not_responding"), (ProblemLayer.PLAYER, "cannot_draw"),
                            (ProblemLayer.PLAYER, "out_of_open_files"), (ProblemLayer.NODE, "start_failed"), (ProblemLayer.NODE, "part_stopped")})
_SCREEN: Final = frozenset({(ProblemLayer.PORT, "disconnected"), (ProblemLayer.DISPLAY, "not_responding"), (ProblemLayer.DISPLAY, "off"),
                            (ProblemLayer.DISPLAY, "another_input")})
_NO_ONE_HEARD: Final = frozenset({(ProblemLayer.CENTRAL, "background_stopped"), (ProblemLayer.CENTRAL, "nodes_unreachable")})
# A Frame's problem -> the alarms that say why. A code with no row is explained by nothing.
_EXPLAINS: Final[Mapping[ProblemCode, frozenset[tuple[ProblemLayer, str]]]] = MappingProxyType({
    ProblemCode.APP_ABSENT: _PLAYER, ProblemCode.APP_UNRESPONSIVE: _PLAYER,
    ProblemCode.APP_DESCRIPTOR_LIMIT: _PLAYER, ProblemCode.CANNOT_DRAW: _PLAYER,
    ProblemCode.PICTURE_NOT_ON_SCREEN: _PLAYER | _SCREEN, ProblemCode.DISPLAY_DISCONNECTED: _SCREEN,
    ProblemCode.NO_INSTRUCTION: _NO_ONE_HEARD | {(ProblemLayer.CENTRAL, "no_instructions"), (ProblemLayer.CENTRAL, "not_planning")},
    ProblemCode.HUB_UNREACHABLE: _NO_ONE_HEARD, ProblemCode.WORKER_STOPPED: _NO_ONE_HEARD,
    ProblemCode.PI_NOT_LINKED: _NO_ONE_HEARD | {(ProblemLayer.NODE, "offline")},
    ProblemCode.NO_REPORT: _NO_ONE_HEARD | _PLAYER | {(ProblemLayer.NODE, "offline")}})
_DARK: Final = frozenset({StatusWord.NOT_SHOWING, StatusWord.CANT_TELL})
_LIT: Final = frozenset({Row.SHOWING, Row.SHOWING_WITH_TROUBLE})


def problems_seen(fleet: FleetLook, frames: Collection[FrameSeen], scheduler: SchedulerFacts) -> Look:
    """PURE. The look: every alarm of a Node and of Central, and every Frame with no picture."""
    wrong = {finding.key: finding for finding in (*_nodes(fleet.nodes), *_central(fleet.central))}
    kept = _words_kept(scheduler)
    under_way = {node.device_id for node in fleet.nodes if node.under_way}
    if kept:
        for frame in frames:
            if frame.word in _DARK or _still_starting(frame, under_way):
                key = ProblemKey(ProblemLayer.FRAME, frame.frame_id, "", PICTURE)
                title, text = frame_words(frame.name, frame.word)
                wrong[key] = Finding(key, title, text, explained=_explained(frame, fleet.central, wrong))
    nodes = {node.device_id: node for node in fleet.nodes}
    by_id = {frame.frame_id: frame for frame in frames}

    def otherwise(key: ProblemKey) -> Verdict:
        if key.layer is ProblemLayer.FRAME:
            return _frame_otherwise(by_id.get(key.subject), kept)
        if key.layer is ProblemLayer.CENTRAL:
            return Verdict.NOT_KNOWN if fleet.central.state is CentralWord.STARTING else Verdict.CLEAR
        return _node_otherwise(nodes.get(key.subject), key)
    return Look(wrong, otherwise)


def _still_starting(frame: FrameSeen, under_way: Collection[str]) -> bool:
    """Its Player is starting and nothing asked for that: a Player that stops at every start is only ever
    starting. Photos being prepared are no fault, however long a video takes."""
    return frame.word is StatusWord.GETTING_READY and frame.row is Row.ON_THE_WAY and frame.device_id not in under_way


def _words_kept(scheduler: SchedulerFacts) -> bool:
    step = scheduler.steps.get(JobName.STATUS)
    return (step is not None and step.status == "ok"
            and scheduler.status in (SchedulerStatus.OK, SchedulerStatus.DEGRADED))


def _nodes(nodes: Collection[NodeLook]) -> Iterator[Finding]:
    for node in nodes:
        # A Node nobody named is called by its Frames already (central/fleet/node_names.py): only which of
        # two a port feeds is left to say.
        named = node.given_name is not None
        every = tuple(sorted(frame.name for frame in node.frames.values())) if named else ()
        if node.went_back is not None:
            title, text = went_back_words(node.name, node.went_back.version, every)
            yield Finding(ProblemKey(ProblemLayer.NODE, node.device_id, "", WENT_BACK), title, text)
        for need in node.needs:
            if need.severity is NeedSeverity.ALARM:
                part = _part(need)
                fed = (node.frames[part].name,) if part in node.frames and (named or len(node.frames) > 1) else every
                title, text = node_words(node.name, need.layer, str(need.word), fed)
                yield Finding(ProblemKey(ProblemLayer(need.layer), node.device_id, part, str(need.word)), title, text)


def _part(need: NeedsYou) -> str:
    return need.output_id if need.layer in ("port", "display") else ""


def _central(central: CentralLayerView) -> Iterator[Finding]:
    for fault in central.faults:
        if fault.severity is NeedSeverity.ALARM:
            title, text = central_words(fault.code.value, tuple(frame.name for frame in fault.frames))
            yield Finding(ProblemKey(ProblemLayer.CENTRAL, CENTRAL, "" if fault.job is None else fault.job.value,
                                     fault.code.value), title, text)


def _explained(frame: FrameSeen, central: CentralLayerView, wrong: Mapping[ProblemKey, Finding]) -> bool:
    explains = frozenset() if frame.problem is None else _EXPLAINS.get(frame.problem, frozenset())
    for key in wrong:
        if (key.layer, key.code) not in explains:
            continue
        if key.layer is ProblemLayer.CENTRAL:
            if key.code != CentralFaultCode.NO_INSTRUCTIONS or any(
                    frame.frame_id == named.id for fault in central.faults
                    if fault.code is CentralFaultCode.NO_INSTRUCTIONS for named in fault.frames):
                return True
        elif key.subject == frame.device_id and key.part in ("", frame.output_id):
            return True
    return False


def _frame_otherwise(frame: FrameSeen | None, kept: bool) -> Verdict:
    """Gone: removed, or being set up again (somebody is at it). Not known: its word is not kept now, or it
    is resting, getting ready, or wrong while its display is meant to be off."""
    if frame is None or frame.row is Row.SETUP:
        return Verdict.GONE
    return Verdict.CLEAR if kept and frame.row in _LIT else Verdict.NOT_KNOWN


def _node_otherwise(node: NodeLook | None, key: ProblemKey) -> Verdict:
    if node is None:
        return Verdict.GONE
    if key.code == WENT_BACK:
        return Verdict.GONE           # a day has passed, or a version was chosen for it: nothing to call over
    layers, reach = node.layers, node.layers.node.reach
    if node.under_way or reach == "cant_tell":
        return Verdict.NOT_KNOWN
    if (key.layer, key.code) == (ProblemLayer.NODE, "offline"):
        return Verdict.CLEAR if reach == "online" else Verdict.GONE      # offline, and it feeds no Frame now
    if reach == "offline":
        return Verdict.NOT_KNOWN
    if key.layer is ProblemLayer.NODE:
        return Verdict.NOT_KNOWN if layers.node.wrong == CANT_TELL else Verdict.CLEAR
    if key.layer is ProblemLayer.PLAYER:
        return Verdict.NOT_KNOWN if layers.player.state is PlayerWord.CANT_TELL else Verdict.CLEAR
    port = next((port for port in layers.ports if port.output_id == key.part), None)
    if port is None or key.part not in node.frames:
        return Verdict.GONE
    if port.meant_off or port.state is PortConnection.CANT_TELL:
        return Verdict.NOT_KNOWN
    if key.layer is ProblemLayer.DISPLAY and port.display.state is DisplayWord.CANT_TELL:
        return Verdict.NOT_KNOWN
    return Verdict.CLEAR


__all__ = ["CENTRAL", "PICTURE", "FrameSeen", "problems_seen"]
