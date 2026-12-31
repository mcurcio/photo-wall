"""When an HDMI port or a Display is in which state: the rules behind the two statements the display
controller makes of them (decision 0038, step 5; contracts/node_ports.py). Pure: the caller gathers the
facts (appliance/display_host/layer_statements.py) and passes the Node's running clock.

The port keeps two times (`PortTimes`): since when a picture is due on it (connected, and not off on
purpose) and since when nothing has been drawn all that while. They are stated only once they have
lasted FIRST_PHOTO_WINDOW_MS (contracts/node_faults.py), so a healthy start states neither, and the
card on the port's screen and Central both read them as a fault that counts. The Display is judged by
its own last answer alone; what the Pi did to its picture says nothing of it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from appliance.display_host.handoff_cause import NotHandedOff
from contracts.fault_order import PortSays
from contracts.layers import DisplayWord, PortConnection, PortPicture, PortReason
from contracts.node_faults import FIRST_PHOTO_WINDOW_MS
from contracts.node_output import DisplayIdentity, PowerResult
from contracts.node_ports import DisplayState, PortState
from contracts.since_clock import SinceClock

_REASONS: Final = {NotHandedOff.NO_FRAME: PortReason.NO_FRAME_PLACED, NotHandedOff.NO_RUN: PortReason.NO_PLAYER}


@dataclass(frozen=True, slots=True)
class PortFacts:
    """What the controller knows of one HDMI port now."""
    output_id: str
    connected: bool | None                    # None: neither the kernel nor the compositor says
    picture_size: tuple[int, int] | None      # the mode Weston runs
    drawn: bool                               # handed to a run and held: a picture plane or Display's own drawing
    off: bool                                 # dark on purpose: its off was carried out
    not_handed_off: NotHandedOff | None


@dataclass(frozen=True, slots=True)
class PortTimes:
    """Since when, on the Node's running clock; kept over a restart of the controller."""
    due_ms: int | None = None                 # connected and not off since
    nothing_ms: int | None = None             # and nothing drawn since


def port_times(facts: PortFacts, kept: PortTimes, now_ms: int) -> PortTimes:
    """The port's times now. A changed reason keeps both; drawn clears `nothing_ms`; off, disconnected
    or not known clears both."""
    if facts.connected is not True or facts.off:
        return PortTimes()
    due = now_ms if kept.due_ms is None else kept.due_ms
    if facts.drawn:
        return PortTimes(due)
    return PortTimes(due, now_ms if kept.nothing_ms is None else kept.nothing_ms)


def port_says(facts: PortFacts, times: PortTimes, now_ms: int) -> PortSays[int]:
    """The port's word for contracts/fault_order.py; each time only once it has lasted
    FIRST_PHOTO_WINDOW_MS. Off in force: nothing is drawn, off on purpose."""
    if facts.connected is None:
        return PortSays(PortConnection.CANT_TELL, PortPicture.CANT_TELL, None, None, None)
    if not facts.connected:
        return PortSays(PortConnection.DISCONNECTED, PortPicture.NOTHING, None, None, None)
    if facts.off:
        return PortSays(PortConnection.CONNECTED, PortPicture.NOTHING, PortReason.OFF_ON_PURPOSE, None, None)
    due, nothing = (None if since is None or now_ms - since < FIRST_PHOTO_WINDOW_MS else since
                    for since in (times.due_ms, times.nothing_ms))
    if facts.drawn:
        return PortSays(PortConnection.CONNECTED, PortPicture.DRAWN, None, due, None)
    reason = None if facts.not_handed_off is None else _REASONS[facts.not_handed_off]
    return PortSays(PortConnection.CONNECTED, PortPicture.NOTHING, reason, due, nothing)


def port_state(facts: PortFacts, says: PortSays[int], clock: SinceClock) -> PortState:
    """The port's statement on the bus: what it says, in set times, with its picture's size."""
    return PortState(
        output_id=facts.output_id, connection=says.connection,
        picture_size=facts.picture_size if says.connection is PortConnection.CONNECTED else None,
        picture=says.picture, why_nothing=says.why_nothing,
        picture_due_since=None if says.picture_due_since is None else clock.set_time(says.picture_due_since),
        nothing_since=None if says.nothing_since is None else clock.set_time(says.nothing_since))


@dataclass(frozen=True, slots=True)
class DisplayAnswer:
    """What the display itself answered, and when on the Node's running clock."""
    word: DisplayWord                         # ON, OFF or ANOTHER_INPUT
    at_ms: int


@dataclass(frozen=True, slots=True)
class DisplayFacts:
    """What the controller has heard of the Display on one port."""
    output_id: str
    connected: bool | None
    identity: DisplayIdentity | None          # the one there now, else the last one seen
    answer: DisplayAnswer | None              # its last answer, of this display
    asked_in_vain: bool                       # the newest thing asked of it got no answer
    drops_signal_when_off: bool
    last_power_change: PowerResult | None


def display_state(facts: DisplayFacts, clock: SinceClock) -> DisplayState:
    """The Display's statement. Not connected or never answered: Can't tell. Answered before and asked
    in vain since: Not responding. Else its answer."""
    answer = facts.answer
    if facts.connected is not True or answer is None:
        word = DisplayWord.CANT_TELL
    else:
        word = DisplayWord.NOT_RESPONDING if facts.asked_in_vain else answer.word
    return DisplayState(output_id=facts.output_id, state=word,
                        last_answered=None if answer is None else clock.set_time(answer.at_ms),
                        identity=facts.identity, drops_signal_when_off=facts.drops_signal_when_off,
                        last_power_change=facts.last_power_change)


__all__ = ["DisplayAnswer", "DisplayFacts", "PortFacts", "PortTimes", "display_state", "port_says", "port_state",
           "port_times"]
