"""The one order of fault (decisions 0037 and 0038): when nothing is drawn on an HDMI port, which of the
layers' statements says why. Stdlib and contracts only, pure. Read by Central (the port's line on the
Node's page, and the cause of a dark Frame) and by the health judge on the Node (the card on the dark
screen), so the two never disagree.

The order is FAULT_ORDER: the Node, its Player, the port, the Display, then the Player's own reason for
the Frame there. The Node's and the Display's words explain no missing picture by themselves, so
`nothing_drawn` takes the other three; FAULT_ORDER is also the order in which a reader lists what is
wrong with a Node.

Each explanation says whether the wall shows it: `code`, its row of contracts/node_faults.py, is set
once the fault counts (the Player's at once; the port's and the Frame's once their statement says since
when, which it does after the allowed time) and None before that or when the wall says nothing of it.
The card takes the first with a code (`shown_on_the_wall`), and so does a Frame's cause (`frame_cause`,
which differs in one case until step 7 of decision 0038); the port's line takes the first.

The times are the statements' own, all of one Node's one clock: any totally ordered value (Central:
seconds of the set times; the Node: milliseconds since its start).
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from contracts.layers import (
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortConnection,
    PortPicture,
    PortReason,
)
from contracts.node_faults import PLAYER_REASON_CODES


class FaultLayer(StrEnum):
    """Whose statement it is, in the one order of fault."""
    NODE = "node"
    PLAYER = "player"
    PORT = "port"
    DISPLAY = "display"
    FRAME = "frame"          # the Player's reason for one Frame


FAULT_ORDER: Final[tuple[FaultLayer, ...]] = tuple(FaultLayer)
NOTHING_TO_SHOW: Final = "nothing_to_show"     # the catalogue code when no layer knows why
_PORT_CODES: Final[dict[PortReason, str | None]] = {
    PortReason.OFF_ON_PURPOSE: None,
    PortReason.NO_FRAME_PLACED: "no_frame_placed",
    PortReason.NO_PLAYER: "screen_not_told",
}


@dataclass(frozen=True, slots=True)
class PlayerSays[T: (int, float)]:
    """What the Player's statement holds of it (contracts/node_player.py `PlayerState`)."""
    word: PlayerWord
    why_stopped: PlayerStopped | None
    notes: tuple[PlayerNote, ...]
    wrong_since: T | None


@dataclass(frozen=True, slots=True)
class PortSays[T: (int, float)]:
    """What the port's statement holds of it (contracts/node_ports.py `PortState`)."""
    connection: PortConnection
    picture: PortPicture
    why_nothing: PortReason | None
    picture_due_since: T | None
    nothing_since: T | None


@dataclass(frozen=True, slots=True)
class FrameSays[T: (int, float)]:
    """Why the Player draws nothing on the Frame there (contracts/node_state.py `FrameNotDrawn`)."""
    reason: PlayerReason
    since: T


@dataclass(frozen=True, slots=True)
class NothingDrawn[T: (int, float)]:
    """One explanation: whose statement, its own word for it (None: nothing is drawn and no layer knows
    why, said by the port), the catalogue code the wall shows for it and since when (both None while the
    wall says nothing of it; `since` None with a code: its statement does not say)."""
    layer: FaultLayer
    reason: PlayerWord | PlayerNote | PortReason | PlayerReason | None
    code: str | None
    since: T | None


def nothing_drawn[T: (int, float)](player: PlayerSays[T] | None, port: PortSays[T] | None,
                                   frame: FrameSays[T] | None) -> tuple[NothingDrawn[T], ...]:
    """Every explanation the statements hold for one port, in the one order of fault; a statement not
    made is None. Empty for a port that was never stated or has no screen on it. A Player that has
    stopped, does not answer or is out of open files is an explanation also while its last picture still
    stands on the port, and while nobody can tell what is on it (the display controller is down): it is
    the Player's own word, and all there is then. Its reason for the Frame counts only while it is
    RUNNING: a run that ended cannot take its last one back."""
    if port is None or port.connection is PortConnection.DISCONNECTED:
        return ()
    nothing = port.picture is PortPicture.NOTHING
    found = _player(player, nothing)
    if port.connection is PortConnection.CANT_TELL:
        return tuple(found)
    if nothing and port.why_nothing is not None:
        code = _PORT_CODES[port.why_nothing] if port.nothing_since is not None else None
        found.append(NothingDrawn(FaultLayer.PORT, port.why_nothing, code, port.nothing_since if code else None))
    elif frame is not None and player is not None and player.word is PlayerWord.RUNNING:
        due = port.picture_due_since
        found.append(NothingDrawn(FaultLayer.FRAME, frame.reason,
                                  None if due is None else PLAYER_REASON_CODES[frame.reason],
                                  None if due is None else max(due, frame.since)))
    elif port.nothing_since is not None:
        found.append(NothingDrawn(FaultLayer.PORT, None, NOTHING_TO_SHOW, port.nothing_since))
    return tuple(found)


def shown_on_the_wall[T: (int, float)](found: Sequence[NothingDrawn[T]]) -> NothingDrawn[T] | None:
    """The one the card names: the first with a code. While the Player is starting up it is the explanation
    itself, so the card does not say that nobody knows why (`NOTHING_TO_SHOW`)."""
    cause = frame_cause(found)
    starting = any(one.reason is PlayerWord.STARTING_UP for one in found)
    return None if starting and cause is not None and cause.code == NOTHING_TO_SHOW else cause


def frame_cause[T: (int, float)](found: Sequence[NothingDrawn[T]]) -> NothingDrawn[T] | None:
    """What a dark Frame's cause is read from: the first with a code. The card's rule but for a Player
    starting up, where a Frame keeps the words it had: what Home says then is step 7's (N3 is open)."""
    return next((one for one in found if one.code is not None), None)


def _player[T: (int, float)](player: PlayerSays[T] | None, nothing: bool) -> list[NothingDrawn[T]]:
    """The Player's own explanations. A Player that could not be prepared is the Node's fault to state,
    so the wall shows the port's reason there, as it always did."""
    if player is None:
        return []
    found: list[NothingDrawn[T]] = []
    if player.word is PlayerWord.STOPPED and player.why_stopped is not PlayerStopped.NOT_PREPARED:
        found.append(NothingDrawn(FaultLayer.PLAYER, player.word, "app_absent", player.wrong_since))
    elif player.word is PlayerWord.NOT_RESPONDING:
        found.append(NothingDrawn(FaultLayer.PLAYER, player.word, "app_unresponsive", player.wrong_since))
    elif player.word is not PlayerWord.RUNNING and nothing:
        found.append(NothingDrawn(FaultLayer.PLAYER, player.word, None, None))
    if PlayerNote.OUT_OF_OPEN_FILES in player.notes:
        found.append(NothingDrawn(FaultLayer.PLAYER, PlayerNote.OUT_OF_OPEN_FILES, "app_descriptor_limit",
                                  player.wrong_since))
    if PlayerNote.CANNOT_DRAW in player.notes and nothing:
        found.append(NothingDrawn(FaultLayer.PLAYER, PlayerNote.CANNOT_DRAW, None, None))
    return found


__all__ = ["FAULT_ORDER", "NOTHING_TO_SHOW", "FaultLayer", "FrameSays", "NothingDrawn", "PlayerSays", "PortSays",
           "frame_cause", "nothing_drawn", "shown_on_the_wall"]
