"""The words each layer of the node stack states about itself on the Node's NATS API, and the one rule
every reader reads them by (decision 0038). Stdlib only, so every side imports it: the Node's programs
that state and that draw the card, Central, and the generator of Galleria's copy.
The Node's own words are here too (`NodeFault`, `StartStepName`), stated by HostCore (`host/node`,
contracts/node_state.py); `node_wrong` is their reading rule, as `layer_word` is every other layer's.
So are the HDMI port's and its Display's (stated by the display controller, contracts/node_ports.py)
and why a Frame is not drawn (`PlayerReason`, stated by the Player, contracts/node_state.py
`FrameNotDrawn`). Which of them explains a screen with nothing on it is contracts/fault_order.py's.
Two rules more read a port: `cable_word`, when its Disconnected says nothing of the cable, and
`frame_showing`, whether a Frame is showing given its Player's and its port's words.

Each layer has one writer, and its statement is complete when read: a reader never joins two
statements to learn one layer's health. The Player's is written by the program that starts it (the
app broker, `apps/player`, contracts/node_player.py), because a Player that is starting, frozen or
dead cannot say so.

`layer_word` is the one reading rule: a Node Central or Home Assistant cannot reach, or a statement
not written yet (or one the contract refuses), reads `cant_tell`; else the word as stated. Whether
the Node is reached is the reader's own fact: Central's is its link's first read since the Node's
bus started (central/fleet/node_bus_presence.py), Home Assistant's is its one read of the Node.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Final, Literal

CANT_TELL: Final = "cant_tell"   # the member every layer's words hold


class PlayerWord(StrEnum):
    """The Player's state, in its starter's words.

    STARTING_UP: the Node boots, or a Restart has stopped the old run, until the new run first
    answers. RUNNING: the run answers, screen or no screen. NOT_RESPONDING: the run has not answered
    for the allowed time; it stays so until a new run starts, even if the old one answers again.
    STOPPED: the run ended, could not start, or its software could not be prepared (`PlayerStopped`
    says which). CANT_TELL: the program that starts it has stopped,
    or started anew and has not heard from the run it found.
    """
    STARTING_UP = "starting_up"
    RUNNING = "running"
    NOT_RESPONDING = "not_responding"
    STOPPED = "stopped"
    CANT_TELL = "cant_tell"


class PlayerStopped(StrEnum):
    """Why a stopped Player has no run. ENDED: the newest run ended. COULD_NOT_START: the start of one
    failed. NOT_PREPARED: the Node's start failed before there was anything to start (what failed, and
    its numbers, are the Node's to state: `NodeState.start`)."""
    ENDED = "ended"
    COULD_NOT_START = "could_not_start"
    NOT_PREPARED = "not_prepared"


class PlayerNote(StrEnum):
    """What is wrong with the run the statement names, beside its word. CANNOT_DRAW: it runs, with a
    screen, and could not start drawing. OUT_OF_OPEN_FILES: at its limit, so it can open nothing."""
    LOW_ON_OPEN_FILES = "low_on_open_files"
    OUT_OF_OPEN_FILES = "out_of_open_files"
    NO_GRAPHICS_PROCESSOR = "no_graphics_processor"
    CANNOT_DRAW = "cannot_draw"


class PlayerRestartStep(StrEnum):
    """How far the newest Restart got: the old run stopped, then the new one started; or it ended on
    the one that could not be done. Nothing on the Node repeats it."""
    STOPPED = "stopped"
    STARTED = "started"
    COULD_NOT_STOP = "could_not_stop"
    COULD_NOT_START = "could_not_start"


class PlayerRestartOutcome(StrEnum):
    """The answer to a Restart, given before anything is stopped. ACCEPTED: this ask ends the run it
    names (none: a stopped Player) and starts exactly one. ALREADY_DONE: this ask was served on this
    boot, or the boot or run it names is no longer the current one; nothing is done. Refused, nothing
    done: ANOTHER_IN_PROGRESS, PLAYER_NOT_PREPARED (its software is not ready to start)."""
    ACCEPTED = "accepted"
    ALREADY_DONE = "already_done"
    ANOTHER_IN_PROGRESS = "another_in_progress"
    PLAYER_NOT_PREPARED = "player_not_prepared"


class NodeFault(StrEnum):
    """What is wrong with the Node, in the order it states them. START_FAILED: `NodeState.start` says
    which step, why and its numbers. PART_STOPPED: a part of the Node's own software is down (never
    the Player: that is the Player's to state)."""
    TOO_HOT = "too_hot"
    LOW_POWER = "low_power"
    STORAGE_LOW = "storage_low"
    CLOCK_NOT_SET = "clock_not_set"
    START_FAILED = "start_failed"
    PART_STOPPED = "part_stopped"


class StartStepName(StrEnum):
    """How far the Node's start got: the step it is in, or DONE. The order is the order of the start."""
    HANDOFF = "handoff"
    STORAGE = "storage"
    PREPARE_PLAYER = "prepare_player"
    DONE = "done"


class NodeRebootOutcome(StrEnum):
    """The answer to a Reboot, given before the Node goes down. ACCEPTED: this ask reboots it.
    ALREADY_DONE: this ask was served on this boot, or names a boot that is no longer the current one;
    nothing is done. Refused, nothing done: ALREADY_REBOOTING (another ask's reboot is under way),
    REBOOT_NOT_POSSIBLE (a reboot asked on this boot could not be begun)."""
    ACCEPTED = "accepted"
    ALREADY_DONE = "already_done"
    ALREADY_REBOOTING = "already_rebooting"
    REBOOT_NOT_POSSIBLE = "reboot_not_possible"


class PortConnection(StrEnum):
    """Whether a screen is on the HDMI port, as the Node's kernel and compositor see it. A port with
    nothing on it since the start is DISCONNECTED. CANT_TELL: the display controller has stopped."""
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    CANT_TELL = "cant_tell"


class PortPicture(StrEnum):
    """Whether anything is drawn on the port, by what the compositor shows there. NOTHING: no picture
    plane and no drawing of Display's own, or it is dark on purpose (its off was carried out)."""
    DRAWN = "drawn"
    NOTHING = "nothing"
    CANT_TELL = "cant_tell"


class PortReason(StrEnum):
    """Why nothing is drawn, as far as the port's own program knows. A cable out is its connection,
    never repeated here. NO_PLAYER: the display controller has not heard which Player draws."""
    OFF_ON_PURPOSE = "off_on_purpose"
    NO_FRAME_PLACED = "no_frame_placed"
    NO_PLAYER = "no_player"


class PlayerReason(StrEnum):
    """Why the Player draws nothing on a Frame something is wanted on (player/frame_black.py)."""
    NO_PLAN = "no_plan"
    NO_TIME = "no_time"
    PHOTO_NOT_ARRIVED = "photo_not_arrived"
    PHOTO_CANNOT_BE_DRAWN = "photo_cannot_be_drawn"
    WAITING_TO_START = "waiting_to_start"
    NO_PHOTO_FOR_IT = "no_photo_for_it"
    PLAYER_CANNOT_DRAW = "player_cannot_draw"   # its renderer could not be made: it draws nothing at all


class DisplayWord(StrEnum):
    """The Display's state, by its own last answer. A Display is asked only around a power change, so
    ON is what it said then. NOT_RESPONDING: it did not answer, and it has answered before.
    CANT_TELL: never asked, unable to say, not connected, or the display controller has stopped."""
    ON = "on"
    OFF = "off"
    ANOTHER_INPUT = "another_input"
    NOT_RESPONDING = "not_responding"
    CANT_TELL = "cant_tell"


# What is wrong with a Node as it states it: its faults (none: healthy), or `cant_tell`.
NodeWrong = tuple[NodeFault, ...] | Literal["cant_tell"]


def node_wrong(stated: NodeWrong | None, *, reached: bool) -> NodeWrong:
    """The Node's faults as a reader shows them: `cant_tell` while the Node is not reached or states
    nothing (`stated` None), else as stated."""
    if not reached or stated is None:
        return CANT_TELL
    return stated


def layer_word[W: StrEnum](words: type[W], stated: W | None, *, reached: bool) -> W:
    """The word a reader shows for a layer whose vocabulary is `words`: `cant_tell` while the Node is
    not reached or nothing is stated (`stated` None), else the word as stated."""
    if not reached or stated is None:
        return words(CANT_TELL)
    return stated


def cable_word(stated: PortConnection | None, *, meant_off: bool, drops_signal_when_off: bool) -> PortConnection | None:
    """The port's connection as a reader judges a cable by it: CANT_TELL in place of DISCONNECTED while the
    Display there is meant to be off and has been seen to leave its port when off; else as stated (None:
    nothing stated)."""
    if stated is PortConnection.DISCONNECTED and meant_off and drops_signal_when_off:
        return PortConnection.CANT_TELL
    return stated


def frame_showing(reported: bool | None, *, player: PlayerWord | None, port: PortConnection | None,
                  why_nothing: PortReason | None = None) -> bool | None:
    """Whether a Frame is showing, as any reader of its Node says it. `reported`: the Player's own report of
    the Frame (None: none for it as it is placed now). False: the Player is STARTING_UP, NOT_RESPONDING or
    STOPPED, or the port is DISCONNECTED or states it is OFF_ON_PURPOSE (`why_nothing`: its reason for
    drawing nothing), whatever was reported last. None (nobody can tell): no word for
    the Player, or CANT_TELL, or no report. A port that is CANT_TELL or not stated leaves the Player's
    report standing: it drew, and nobody says the screen is gone."""
    if port is PortConnection.DISCONNECTED or why_nothing is PortReason.OFF_ON_PURPOSE or player in (
            PlayerWord.STARTING_UP, PlayerWord.NOT_RESPONDING, PlayerWord.STOPPED):
        return False
    return reported if player is PlayerWord.RUNNING else None


__all__ = ["CANT_TELL", "DisplayWord", "NodeFault", "NodeRebootOutcome", "NodeWrong", "PlayerNote", "PlayerReason",
           "PlayerRestartOutcome", "PlayerRestartStep", "PlayerStopped", "PlayerWord", "PortConnection", "PortPicture",
           "PortReason", "StartStepName", "cable_word", "frame_showing", "layer_word", "node_wrong"]
