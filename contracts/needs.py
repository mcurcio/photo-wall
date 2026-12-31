"""Which of a Node's stated words call for a person, and how badly (decisions 0038 and 0055). Stdlib and
contracts only, pure: the one rule Central's Hardware (central/fleet/needs_you.py) and the Pi's own page
(appliance/page/view.py) both read, so the two never disagree about one word.

Not here, because it takes more than a layer's word: whether a Frame is on the port (a spare is missed by
nobody), a Node that is not reached, what a request under way brings about by itself, and a screen with
nothing on it (contracts/fault_order.py). `cant_tell` never calls for anyone: nobody can be sent to fix
what is not known.
"""
from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from contracts.layers import (
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerWord,
    PortConnection,
    cable_word,
)


class NeedSeverity(StrEnum):
    """ALARM: photos stop, or will. NOTICE: it works, and wants a look."""
    ALARM = "alarm"
    NOTICE = "notice"


# Every fault and note has a severity: a new one without a row fails the tests that hold these whole.
NODE_SEVERITY: Final[Mapping[NodeFault, NeedSeverity]] = MappingProxyType({
    NodeFault.TOO_HOT: NeedSeverity.ALARM, NodeFault.LOW_POWER: NeedSeverity.NOTICE,
    NodeFault.STORAGE_LOW: NeedSeverity.NOTICE, NodeFault.CLOCK_NOT_SET: NeedSeverity.NOTICE,
    NodeFault.START_FAILED: NeedSeverity.ALARM, NodeFault.PART_STOPPED: NeedSeverity.ALARM})
NOTE_SEVERITY: Final[Mapping[PlayerNote, NeedSeverity]] = MappingProxyType({
    PlayerNote.LOW_ON_OPEN_FILES: NeedSeverity.NOTICE, PlayerNote.OUT_OF_OPEN_FILES: NeedSeverity.ALARM,
    PlayerNote.NO_GRAPHICS_PROCESSOR: NeedSeverity.NOTICE, PlayerNote.CANNOT_DRAW: NeedSeverity.ALARM})


def player_need(word: PlayerWord) -> NeedSeverity | None:
    """Nothing starts a stopped Player, or one that does not answer, by itself."""
    return NeedSeverity.ALARM if word in (PlayerWord.STOPPED, PlayerWord.NOT_RESPONDING) else None


def cable_need(connection: PortConnection, *, meant_off: bool, drops_signal_when_off: bool) -> NeedSeverity | None:
    """A cable out, unless the Display there is meant to be off and is known to leave its port then."""
    judged = cable_word(connection, meant_off=meant_off, drops_signal_when_off=drops_signal_when_off)
    return NeedSeverity.ALARM if judged is PortConnection.DISCONNECTED else None


def display_need(word: DisplayWord, *, meant_off: bool) -> NeedSeverity | None:
    """A Display meant to be off may be off or on another input."""
    wrong = word is DisplayWord.NOT_RESPONDING or (
        word in (DisplayWord.OFF, DisplayWord.ANOTHER_INPUT) and not meant_off)
    return NeedSeverity.ALARM if wrong else None


__all__ = ["NODE_SEVERITY", "NOTE_SEVERITY", "NeedSeverity", "cable_need", "display_need", "player_need"]
