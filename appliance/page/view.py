"""The Pi's own page as values: what it says, in the order it says it (decision 0055). Pure: it is handed
one reading of the layers' statements, how Central answered and the Node's clock, and returns a `PageView`
that appliance/page/html.py draws.

It judges no layer. The rules are the ones every reader shares: how a word reads (contracts/layers.py),
why there is no picture (contracts/port_shows.py), which word needs a person (contracts/needs.py). Its own
is the top line, and it never says that all is well while something is not known: a Node that cannot be
read, a layer that Can't tell, or a port whose Frame this Pi has not been told of.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Final

from appliance.page import words
from appliance.page.faults import Now, PastFault, PortFault, oldest, past_faults
from appliance.page.statements import Placed, PortStatements, Statements
from contracts.fault_order import NothingDrawn, shown_on_the_wall
from contracts.layers import (
    CANT_TELL,
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerReason,
    PlayerWord,
    PortConnection,
    PortPicture,
    PortReason,
    StartStepName,
    frame_showing,
    layer_word,
    node_wrong,
)
from contracts.needs import (
    NODE_SEVERITY,
    NOTE_SEVERITY,
    NeedSeverity,
    cable_need,
    display_need,
    player_need,
)
from contracts.node_link import NODE_NAME_CHARACTERS
from contracts.node_names import NodeNames, frame_said
from contracts.node_output import decode_set_time
from contracts.node_player import PlayerState
from contracts.node_power import FrameHold
from contracts.node_press import PowerPress
from contracts.node_state import NodeState
from contracts.port_shows import port_shows, why_no_picture
from rules.power_press import with_press

FAULTS_SHOWN: Final = 12
_YEAR_9999: Final = 253_370_764_800


class Severity(Enum):
    """The console's scale (central/console/src/design/tokens.ts)."""
    OK = "ok"
    NOTICE = "notice"
    ALARM = "alarm"
    UNKNOWN = "unknown"


class CentralAnswer(Enum):
    """What came of asking Central's address, this page's own fact. It says that Central answers, not that
    this Node's link to it is up: that is Central's to say (Online)."""
    ANSWERS = "answers"
    NO_ANSWER = "no_answer"
    ASKING = "asking"
    NO_ADDRESS = "no_address"      # this start of the Node was not told where Central is


@dataclass(frozen=True, slots=True)
class NodeClock:
    """`started`: when the Node started, by its clock as it reads now. A stored time before that was
    stored while the clock still said something else. `is_set`: the kernel's own verdict on it."""
    now: float
    started: float
    is_set: bool = True


@dataclass(frozen=True, slots=True)
class At:
    """A moment, drawn in the reader's own time zone."""
    epoch: float


Line = tuple[str | At, ...]


@dataclass(frozen=True, slots=True)
class Chip:
    severity: Severity
    label: str


@dataclass(frozen=True, slots=True)
class Section:
    title: str
    chips: tuple[Chip, ...]
    says: tuple[Line, ...] = ()
    name: str | None = None
    inside: Section | None = None


@dataclass(frozen=True, slots=True)
class FaultRow:
    severity: Severity         # OK once it is over
    what: str
    when: Line


@dataclass(frozen=True, slots=True)
class PowerView:
    """What holds this Pi's Frames on or off, over the buttons. `held`: whether there is a hold to resume from."""
    says: tuple[Line, ...]
    held: bool


@dataclass(frozen=True, slots=True)
class PageView:
    """`power` None: no button would do anything here now. `faults` None: the bus was not read, so nothing is known of them. `faults_left_out`: how many older
    ones are not among them. `faults_since` None: no change has been recorded, or its time is not known."""
    name: str
    about: str | None          # "Raspberry Pi 5 · Version 0.60.0"
    top: Chip
    sections: tuple[Section, ...]
    faults: tuple[FaultRow, ...] | None
    faults_since: At | None
    faults_left_out: int
    clock_set: bool
    power: PowerView | None = None


_CANT_TELL: Final = Chip(Severity.UNKNOWN, words.CANT_TELL_WORD)
_NEED: Final = {NeedSeverity.ALARM: Severity.ALARM, NeedSeverity.NOTICE: Severity.NOTICE, None: Severity.UNKNOWN}
THIS_PI: Final = "This Pi"            # while it is not told its name: it makes none up
NOTHING_NEEDED: Final = "Nothing on this Pi needs you"
NOT_READ: Final = "This Pi's own message bus could not be read just now, so nothing else can be told. The page asks again by itself."


def page_view(stated: Statements | None, central: CentralAnswer, clock: NodeClock) -> PageView:
    """PURE. `stated` None: the Node's bus did not answer."""
    if stated is None:
        return PageView(THIS_PI, None, _CANT_TELL, (Section("Node", (_CANT_TELL,), ((NOT_READ,),)), _central(central)),
                        None, None, 0, clock_set=clock.is_set)
    node = stated.node
    times, faults, begun = _Times(clock), past_faults(stated), oldest(stated)
    ports = tuple(_port(port, stated.player, times, _frame_name(stated.names, port)) for port in stated.ports) or (
        Section("HDMI", (_CANT_TELL,), (("The Node has not said anything about its HDMI ports yet.",),)),)
    return PageView(
        name=THIS_PI if stated.names is None else stated.names.node, about=None if node is None else _about(node, stated.names),
        top=_top(stated), sections=(*ports, _player(stated.player), _node(node), _central(central)),
        faults=tuple(_fault_row(fault, times) for fault in faults[:FAULTS_SHOWN]),
        faults_since=times.at(begun), faults_left_out=max(0, len(faults) - FAULTS_SHOWN), clock_set=clock.is_set,
        power=_power(stated, clock))


# --- the top line -----------------------------------------------------------------------------------

def _top(stated: Statements) -> Chip:
    needs = list(_needs(stated))
    if needs:
        worst = Severity.ALARM if NeedSeverity.ALARM in needs else Severity.NOTICE
        return Chip(worst, "1 thing needs you" if len(needs) == 1 else f"{len(needs)} things need you")
    if _starting(stated):
        return Chip(Severity.NOTICE, words.STARTING)
    return _CANT_TELL if _not_known(stated) else Chip(Severity.OK, NOTHING_NEEDED)


def _needs(stated: Statements) -> Iterator[NeedSeverity]:
    """What needs a person, one each: every fault of the Node, the Player's state and notes, and on a port
    with a Frame its cable, its Display and a picture the wall itself says is missing. A picture the
    Player's own state explains is not counted twice."""
    node, player = stated.node, stated.player
    if node is not None and node.wrong != CANT_TELL:
        yield from (NODE_SEVERITY[fault] for fault in node.wrong)
    if player is not None:
        need = player_need(player.state)
        if need is not None:
            yield need
        yield from (NOTE_SEVERITY[note] for note in player.notes)
    for port in stated.ports:
        if port.placed is Placed.YES:
            yield from _port_needs(port, player)


def _port_needs(port: PortStatements, player: PlayerState | None) -> Iterator[NeedSeverity]:
    """As if a Frame is placed there."""
    yield from (need for need in (_cable(port), _display_need(port)) if need is not None)
    if _dark(port, player):
        yield NeedSeverity.ALARM


def _cable(port: PortStatements) -> NeedSeverity | None:
    """What its cable needs, unless that turns on whether the port is meant to be off and nobody says."""
    if port.port is None:
        return None
    connection, drops = port.port.connection, port.display is not None and port.display.drops_signal_when_off
    return _sure(port, lambda off: cable_need(connection, meant_off=off, drops_signal_when_off=drops))


def _display_need(port: PortStatements) -> NeedSeverity | None:
    if port.display is None:
        return None
    word = port.display.state
    return _sure(port, lambda off: display_need(word, meant_off=off))


def _sure(port: PortStatements, need: Callable[[bool], NeedSeverity | None]) -> NeedSeverity | None:
    if port.meant_off is None:
        return need(False) if need(True) == need(False) else None
    return need(port.meant_off)


def _dark(port: PortStatements, player: PlayerState | None) -> bool:
    """Whether the wall itself says a picture is missing there, for a reason that is the port's or the
    Frame's own: one the Player's state or notes explain is the Player's to say."""
    shown = shown_on_the_wall(port_shows(player, port.port, port.frame))
    return shown is not None and not isinstance(shown.reason, PlayerWord | PlayerNote) \
        and shown.reason is not PlayerReason.PLAYER_CANNOT_DRAW


def _starting(stated: Statements) -> bool:
    node, player = stated.node, stated.player
    return (node is not None and node.start is not None and node.start.step is not StartStepName.DONE) \
        or (player is not None and player.state is PlayerWord.STARTING_UP)


def _not_known(stated: Statements) -> bool:
    """Whether anything that could need a person cannot be told."""
    if node_wrong(None if stated.node is None else stated.node.wrong, reached=True) == CANT_TELL:
        return True
    if layer_word(PlayerWord, None if stated.player is None else stated.player.state, reached=True) is PlayerWord.CANT_TELL:
        return True
    return not stated.ports or any(_port_not_known(port, stated.player) for port in stated.ports)


def _port_not_known(port: PortStatements, player: PlayerState | None) -> bool:
    if port.placed is Placed.NO:
        return False
    if port.port is None or port.port.connection is PortConnection.CANT_TELL:
        return True
    if port.placed is Placed.UNKNOWN and any(True for _ in _port_needs(port, player)):
        return True
    if port.meant_off is None and (port.port.connection is PortConnection.DISCONNECTED or (
            port.display is not None and port.display.state in (DisplayWord.OFF, DisplayWord.ANOTHER_INPUT))):
        return True
    if port.meant_off or port.port.connection is PortConnection.DISCONNECTED or _dark(port, player):
        return False                   # dark on purpose, or judged above
    # A picture that is missing but not yet overdue is no trouble, and no reason to say all is well.
    return port.port.picture is not PortPicture.DRAWN or why_no_picture(player, port.port, port.frame) is not None or _showing(port, player) is not True


def _showing(port: PortStatements, player: PlayerState | None) -> bool | None:
    """Whether the Frame there is showing, by the one rule (contracts/layers.py `frame_showing`)."""
    return frame_showing(None if port.frame is None else port.frame.showing,
                         player=None if player is None else player.state,
                         port=None if port.port is None else port.port.connection,
                         why_nothing=None if port.port is None else port.port.why_nothing)


# --- the sections -----------------------------------------------------------------------------------

def _frame_name(names: NodeNames | None, port: PortStatements) -> str | None:
    """What the Frame Central places on `port` is called (None: none is, or this Pi was not told)."""
    if names is None or port.placed is not Placed.YES:
        return None
    return next((frame.name for frame in names.frames if frame.output_id == port.output_id), None)


def _port(stated: PortStatements, player: PlayerState | None, times: _Times, frame: str | None) -> Section:
    port = stated.port
    word = layer_word(PortConnection, None if port is None else port.connection, reached=True)
    out = _cable(stated)
    severity = Severity.OK if word is PortConnection.CONNECTED else _NEED[out if stated.placed is Placed.YES else None]
    says: list[Line] = []
    if word is PortConnection.CANT_TELL:
        says.append((words.PORT_UNKNOWN,))
    elif word is PortConnection.DISCONNECTED and stated.placed is not Placed.NO:
        says.append((words.CHECK_CABLE if out is not None else words.DROPS_WHEN_OFF,))
    if stated.placed is Placed.NO:
        says.append((words.NO_FRAME,))
    else:
        says += _picture(stated, player, times)
        if stated.placed is Placed.UNKNOWN:
            says.append(("Central has not told this Pi since its bus last started whether a Frame is placed here.",))
    chips = [Chip(severity, words.PORT_STATES[word])]
    if stated.placed is Placed.YES and _dark(stated, player):
        chips.append(Chip(Severity.ALARM, "No picture"))
    return Section(words.port_name(stated.output_id), tuple(chips), tuple(says), name=None if frame is None else frame_said(frame),
                   inside=_display(stated, word, times))


def _picture(stated: PortStatements, player: PlayerState | None, times: _Times) -> Iterator[Line]:
    """What the Frame there presents, or why there is no picture."""
    port, frame = stated.port, stated.frame
    if port is None or port.connection is PortConnection.DISCONNECTED:
        return
    none = why_no_picture(player, port, frame)
    if none is not None:
        yield _no_picture(none, times)
        return
    showing = _showing(stated, player)
    if port.picture is PortPicture.NOTHING:
        yield ("No picture yet.",)     # not overdue, and nobody states a reason
    elif showing is None or frame is None:
        yield ("What is on it cannot be told now: see Player." if player is None or player.state is not PlayerWord.RUNNING
               else "The Player has not said what it shows here.",)
    elif not showing:
        yield ("Not showing: see Player." if frame.showing else "No picture, and the Player gives no reason.",)
    else:
        if frame.presenting is None:
            yield ("Showing a picture.",)
        elif frame.presenting.own:              # its time is this Pi's running clock's while Central is away
            yield ("Showing one of this Pi's own photos.",)
        else:
            yield ("Showing this photo", *_show_time(frame.presenting.since), ".")
        if frame.continuing_since is not None:
            yield ("Playing Central's continuation", *_show_time(frame.continuing_since),
                   ": it goes on by itself past the plan it was given.")


def _show_time(epoch: float) -> Line:
    """Show time is Central's clock as the Player carries it: right whatever the Node's own clock says, and
    never compared with it. Left out where it is no time a person can read."""
    return (" since ", At(epoch)) if 0 < epoch < _YEAR_9999 else ()


def _no_picture(none: NothingDrawn[float], times: _Times) -> Line:
    dark: Line = ("No picture", *times.since(none.since))
    if none.reason is None:
        return (*dark, words.NO_REASON)
    if isinstance(none.reason, PortReason):
        return (*dark, ": ", words.PORT_REASONS[none.reason])
    if isinstance(none.reason, PlayerReason):
        return (*dark, ": ", words.PLAYER_REASONS[none.reason])
    return (*dark, ": ", words.SEE_PLAYER)


def _display(stated: PortStatements, connection: PortConnection, times: _Times) -> Section | None:
    """The Display's own last answer: it is asked only around a power change, so its word is said with when."""
    display = stated.display
    if display is None or (display.identity is None and display.state is DisplayWord.CANT_TELL):
        return None
    identity = display.identity
    name = None if identity is None else identity.name or f"{identity.maker} {identity.product}"
    need = _display_need(stated) if stated.placed is Placed.YES else None
    good = display.state is DisplayWord.ON or (display.state is DisplayWord.OFF and stated.meant_off is True)
    asked = None if display.last_answered is None else times.at(decode_set_time(display.last_answered))
    lines: tuple[Line, ...] = () if asked is None or display.state is DisplayWord.NOT_RESPONDING \
        else (("When last asked, ", asked, "."),)
    says: Line = ()
    if display.state is DisplayWord.CANT_TELL:
        if connection is PortConnection.CONNECTED:
            says = (words.DISPLAY_NOT_ASKED if display.last_power_change is None else words.DISPLAY_CANNOT_SAY,)
    elif need is not None:
        says = ({DisplayWord.OFF: words.DISPLAY_WANTED_ON, DisplayWord.ANOTHER_INPUT: words.DISPLAY_OTHER_INPUT}.get(
            display.state, "It has answered before. Check that it has power."),)
    return Section("Display", (Chip(Severity.OK if good else _NEED[need], words.DISPLAY_STATES[display.state]),),
                   (*((says,) if says else ()), *lines), name=name)


def _power(stated: Statements, clock: NodeClock) -> PowerView | None:
    """All off, All on and Resume schedule (decision 0061), where a Frame is or may be placed: what the Pi
    carries out now, by its own rule (rules/power_press.py)."""
    power = stated.power
    if power is None or all(port.placed is Placed.NO for port in stated.ports):
        return None
    press = power.press
    holds = {hold.frame_id: _held(hold, press) for hold in with_press(power.setup, press).holds
             if hold.until is None or not clock.is_set or decode_set_time(hold.until) > clock.now}
    placed = {port.frame_id: port.output_id for port in stated.ports if port.frame_id is not None}
    if press is not None and press.power is None and press.at is None and not clock.is_set:
        says: list[Line] = [(words.RESUME_WAITS,)]
    else:
        each = [(output, holds.get(frame, (words.BY_SCHEDULE,))) for frame, output in placed.items()] \
            or [(None, line) for line in holds.values()] or [(None, (words.BY_SCHEDULE,))]
        says = list(dict.fromkeys(line for _output, line in each))
        if len(says) > 1:
            called = {port.output_id: _frame_name(stated.names, port) for port in stated.ports}
            named = {output: words.port_name(output) if name is None else frame_said(name) for output, name in called.items()}
            says = [line if output is None else (f"{named[output]}: ", *line) for output, line in each]
    if press is not None and (press.at is not None or clock.is_set):
        says.append((words.NOT_HEARD,))
    return PowerView(tuple(says), held=any(frame in holds for frame in placed or holds))


def _held(hold: FrameHold, press: PowerPress | None) -> Line:
    if press is not None and press.at is None and hold.hold_id == press.press_id:
        return (words.HELD_NO_END.format(power=hold.power.value),)
    return (words.HELD_UNTIL.format(power=hold.power.value),
            words.YOU_RESUME if hold.until is None else At(decode_set_time(hold.until)), ".")


def _player(player: PlayerState | None) -> Section:
    if player is None or player.state is PlayerWord.CANT_TELL:
        return Section("Player", (_CANT_TELL,), ((words.PLAYER_UNKNOWN,),))
    state = player.state
    severity = {PlayerWord.RUNNING: Severity.OK, PlayerWord.STARTING_UP: Severity.NOTICE}.get(state, _NEED[player_need(state)])
    why = {PlayerWord.STARTING_UP: words.PLAYER_STARTING_SAYS, PlayerWord.NOT_RESPONDING: words.PLAYER_NOT_RESPONDING_SAYS,
           PlayerWord.STOPPED: words.PLAYER_STOPPED_UNSAID if player.why_stopped is None
           else words.PLAYER_STOPPED_SAYS[player.why_stopped]}.get(state)
    return Section("Player", (Chip(severity, words.PLAYER_STATES[state]),
                              *(Chip(_NEED[NOTE_SEVERITY[note]], words.PLAYER_NOTES[note]) for note in player.notes)),
                   (*(() if why is None else ((why,),)), *((words.PLAYER_NOTE_SAYS[note],) for note in player.notes)))


def _node(node: NodeState | None) -> Section:
    if node is None or node.wrong == CANT_TELL:
        return Section("Node", (_CANT_TELL,), ((words.NODE_SILENT,),))
    start = node.start
    step = None if start is None or start.failed is not None else words.START_STEPS.get(start.step)
    chips = [Chip(_NEED[NODE_SEVERITY[fault]], words.NODE_FAULTS[fault]) for fault in node.wrong]
    if step is not None:
        chips.insert(0, Chip(Severity.NOTICE, words.STARTING))
    says: list[Line] = [] if step is None else [(f"{step[0].upper()}{step[1:]}.",)]
    for fault in node.wrong:
        says.append((_start_failed(node) if fault is NodeFault.START_FAILED else words.NODE_FAULT_SAYS[fault],))
    return Section("Node", tuple(chips) or (Chip(Severity.OK, words.HEALTHY),), tuple(says))


def _start_failed(node: NodeState) -> str:
    step = None if node.start is None else words.START_STEPS.get(node.start.step)
    return f"{words.NODE_FAULTS[NodeFault.START_FAILED]}: it stopped while {step or 'starting'}."


def _about(node: NodeState, names: NodeNames | None) -> str:
    """Its hardware and version; the end of its serial too while it is not told its name, to know it by."""
    return " · ".join((*(() if node.kind is None else (node.kind,)), f"Version {node.version}",
                       *((f"Serial ends in {node.serial[-NODE_NAME_CHARACTERS:]}",) if names is None else ())))


def _central(answer: CentralAnswer) -> Section:
    chip, says = {
        CentralAnswer.ANSWERS: (Chip(Severity.OK, "Answers"), "This Pi can reach Central."),
        CentralAnswer.NO_ANSWER: (Chip(Severity.NOTICE, "Does not answer"),
                                  "This Pi goes on with the photos it holds. Check that Central runs, and this Pi's network."),
        CentralAnswer.ASKING: (Chip(Severity.UNKNOWN, "Asking"), "This Pi is asking Central now."),
        CentralAnswer.NO_ADDRESS: (_CANT_TELL, "This start of the Pi did not get as far as learning where Central is."),
    }[answer]
    return Section("Central", (chip,), ((says,),))


# --- recent faults ----------------------------------------------------------------------------------

_PORT_FAULTS: Final = {PortFault.DISCONNECTED: "disconnected", PortFault.NO_PICTURE: "had no picture"}


def _fault_row(past: PastFault, times: _Times) -> FaultRow:
    severity, what = _fault_words(past)
    if past.now is Now.ENDED:
        severity = Severity.OK
    began = times.at(past.began)
    ended = times.at(past.ended)
    when: list[str | At] = ["Since ", began] if began is not None and past.now is not Now.ENDED else \
        ["From ", began] if began is not None else ["Began at a time not known"]
    if past.now is Now.HOLDS:
        when.append(", still so")
    elif past.now is Now.NOT_KNOWN:
        when.append("; whether it still is cannot be told")
    elif ended is not None:
        when += [" to " if began is not None else ", over at ", ended]
    else:
        when.append(", over now")
    return FaultRow(severity, what, tuple(when))


def _fault_words(past: PastFault) -> tuple[Severity, str]:
    fault = past.fault
    if isinstance(fault, NodeFault):
        return _NEED[NODE_SEVERITY[fault]], f"Node: {words.NODE_FAULTS[fault]}"
    if isinstance(fault, PlayerNote):
        return _NEED[NOTE_SEVERITY[fault]], f"Player: {words.PLAYER_NOTES[fault]}"
    if isinstance(fault, PlayerWord):
        return Severity.ALARM, f"Player: {words.PLAYER_STATES[fault]}"
    port = words.port_name(past.output_id or "")
    if isinstance(fault, PortFault):
        return Severity.ALARM, f"{port} {_PORT_FAULTS[fault]}"
    return Severity.ALARM, f"Display on {port}: {words.DISPLAY_STATES[fault]}"


class _Times:
    """The Node's own times as the page may show them: none while its clock is not set, and none stored
    before it was (a minute's leeway, for the clock's own steps)."""

    def __init__(self, clock: NodeClock) -> None:
        self._clock = clock

    def at(self, epoch: float | None) -> At | None:
        if epoch is None or not self._clock.is_set or epoch < self._clock.started - 60 or epoch > self._clock.now + 60:
            return None
        return At(epoch)

    def since(self, epoch: float | None) -> Line:
        at = self.at(epoch)
        return () if at is None else (" since ", at)


__all__ = ["NOTHING_NEEDED", "At", "CentralAnswer", "Chip", "FaultRow", "Line", "NodeClock", "PageView", "PowerView", "Section",
           "Severity", "page_view"]
