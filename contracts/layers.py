"""The words each layer of the node stack states about itself on the Node's NATS API, and the one rule
every reader reads them by (decision 0038). Stdlib only, so every side imports it: the Node's programs
that state and that draw the card, Central, and the generator of Galleria's copy.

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
from typing import Final

CANT_TELL: Final = "cant_tell"   # the member every layer's words hold


class PlayerWord(StrEnum):
    """The Player's state, in its starter's words.

    STARTING_UP: the Node boots, or a Restart has stopped the old run, until the new run first
    answers. RUNNING: the run answers, screen or no screen. NOT_RESPONDING: the run has not answered
    for the allowed time; it stays so until a new run starts, even if the old one answers again.
    STOPPED: the run ended, or could not start. CANT_TELL: the program that starts it has stopped,
    or started anew and has not heard from the run it found.
    """
    STARTING_UP = "starting_up"
    RUNNING = "running"
    NOT_RESPONDING = "not_responding"
    STOPPED = "stopped"
    CANT_TELL = "cant_tell"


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


def layer_word[W: StrEnum](words: type[W], stated: W | None, *, reached: bool) -> W:
    """The word a reader shows for a layer whose vocabulary is `words`: `cant_tell` while the Node is
    not reached or nothing is stated (`stated` None), else the word as stated."""
    if not reached or stated is None:
        return words(CANT_TELL)
    return stated


__all__ = ["CANT_TELL", "PlayerNote", "PlayerRestartOutcome", "PlayerRestartStep", "PlayerWord", "layer_word"]
