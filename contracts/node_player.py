"""The Player layer on its Node's NATS API: what the program that starts the Player (the app broker)
states about it, and the one thing it can be asked, Restart (decision 0038). Contracts and pydantic
only: the Node runs it. The words, notes and steps are contracts/layers.py's, which needs no pydantic.

The broker declares the `apps` store line (contracts.node_link.STORE_LINES: fleet pipe):

- `player` (PLAYER_STATE_KEY, the line's state bucket, the one key beside birth): `PlayerState`, the
  Player's own statement, complete when read, put when it changes and stated again at every attach.
  Its one other writer is the broker unit's stop step, which rewrites the last statement as
  `cant_tell` once the broker has stopped.
- `apps.record.player` (PLAYER_STATE_RECORD, the line's record buffer): the same `PlayerState`, one
  record per change, in order, so a reader that follows a Restart misses no step between two reads.
- `restart` (PLAYER_RESTART_METHOD, the broker's one bus method): `PlayerRestart` in,
  `PlayerRestartAnswer` out, answered before anything is stopped. Judged in this order: a request
  id already served on this boot, or another boot: `already_done`; nothing prepared to start:
  `player_not_prepared`; a run that is no longer the current one: `already_done`; a restart in
  progress: `another_in_progress`; else `accepted`. So one ask delivered twice never starts a Player
  twice. The Restart ends on `PlayerState` alone.

`boot` is in the Player's statement as it is in the Node's, so an ask is named from one statement and
a reader sees the Node rebooted without joining two. A boot and a run are compared only for equality.

Rules this module does NOT own: which word holds (appliance/apps/player_state.py); when a run starts
(appliance/apps/broker.py); a Restart's progress as Central words it (central/fleet/player_restart.py).
"""
from __future__ import annotations

from typing import Annotated, Final, Self

from pydantic import Field, model_validator

from contracts.layers import (
    PlayerNote,
    PlayerRestartOutcome,
    PlayerRestartStep,
    PlayerStopped,
    PlayerWord,
)
from contracts.node_state import BootId, RequestId, SetTime
from contracts.wire_codec import encode
from contracts.wire_model import Model, decoded

APPS_LINE: Final = "apps"                         # contracts.node_link.STORE_LINES["apps"]
APPS_COMPONENT: Final = "apps"                    # the component writing the line, and its birth's name
APPS_SCHEMA_MAJOR: Final = 2                      # the major of the line's record and key below
PLAYER_STATE_KEY: Final = "player"                # the line's state key of PlayerState
PLAYER_STATE_RECORD: Final = "record.player"      # the record's subject under the line
PLAYER_STATE_BYTES: Final = 1024                  # the largest state value or record
PLAYER_RESTART_METHOD: Final = "restart"          # the broker's bus method: PlayerRestart in, PlayerRestartAnswer out
PLAYER_RESTART_BYTES: Final = 512                 # the largest ask or answer

# One start of the Player: its boot and the number of the start in it. Equal or different, never
# ordered, and never taken apart by a reader.
RunId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\.[1-9][0-9]{0,18}$",
                             title="RunId")]


class LastRestart(Model):
    """The newest Restart this boot served: whose ask, how far it got, and the run it started (set
    exactly when `step` is `started`)."""
    request_id: RequestId
    step: PlayerRestartStep
    new_run: RunId | None

    @model_validator(mode="after")
    def _a_started_restart_names_its_run(self) -> Self:
        if (self.step is PlayerRestartStep.STARTED) != (self.new_run is not None):
            raise ValueError("last_restart_run")
        return self


class PlayerState(Model):
    """The Player layer's statement. `run` is the current run: always set while `running` or
    `not_responding`, never while `stopped`; while `starting_up` it is the new run once spawned.
    `version` is the Player software's own (contracts/app_environment.py `deb_version`). `notes` are
    the run's, each at most once, in `PlayerNote` order; a stopped Player has none. `why_stopped` is set
    only while `stopped` (None there: its writer does not say). `wrong_since` is when the fault that keeps
    photos off the wall began, on the Node's clock: the run was found gone, its probes went unanswered
    or it reached its limit of open files; never set while there is none (None with one: not known)."""
    state: PlayerWord
    boot: BootId
    run: RunId | None
    version: Annotated[str, Field(min_length=1, max_length=128)]
    notes: tuple[PlayerNote, ...] = Field(max_length=len(PlayerNote))
    last_restart: LastRestart | None
    why_stopped: PlayerStopped | None = None
    wrong_since: SetTime | None = None

    @model_validator(mode="after")
    def _the_word_and_its_run_agree(self) -> Self:
        answering = self.state in (PlayerWord.RUNNING, PlayerWord.NOT_RESPONDING)
        if (answering and self.run is None) or (self.state is PlayerWord.STOPPED and self.run is not None):
            raise ValueError("player_state_run")
        if self.notes != tuple(note for note in PlayerNote if note in self.notes) or (self.notes and self.run is None):
            raise ValueError("player_state_notes")
        if self.why_stopped is not None and self.state is not PlayerWord.STOPPED:
            raise ValueError("player_state_why_stopped")
        if (self.wrong_since is not None and self.state not in (PlayerWord.STOPPED, PlayerWord.NOT_RESPONDING)
                and PlayerNote.OUT_OF_OPEN_FILES not in self.notes):
            raise ValueError("player_state_wrong_since")
        return self


class PlayerRestart(Model):
    """An ask of `restart`: its name, and the boot and run the asker read when a person asked. `run`
    None starts a stopped Player."""
    request_id: RequestId
    boot: BootId
    run: RunId | None


class PlayerRestartAnswer(Model):
    """The answer to `restart`, given before anything is stopped or started."""
    outcome: PlayerRestartOutcome


def encode_player_state(state: PlayerState) -> bytes:
    """Canonical JSON of at most PLAYER_STATE_BYTES."""
    return encode(state.model_dump(mode="json"), PLAYER_STATE_BYTES, "player_state_too_large")


def decode_player_state(raw: bytes) -> PlayerState:
    """The statement `raw` encodes; ValueError("player_state") for anything else."""
    return decoded(PlayerState, raw, PLAYER_STATE_BYTES, "player_state")


def encode_player_restart(ask: PlayerRestart) -> bytes:
    """Canonical JSON of at most PLAYER_RESTART_BYTES."""
    return encode(ask.model_dump(mode="json"), PLAYER_RESTART_BYTES, "player_restart_too_large")


def decode_player_restart(raw: bytes) -> PlayerRestart:
    """The ask `raw` encodes; ValueError("player_restart") for anything else."""
    return decoded(PlayerRestart, raw, PLAYER_RESTART_BYTES, "player_restart")


def encode_player_restart_answer(answer: PlayerRestartAnswer) -> bytes:
    """Canonical JSON of at most PLAYER_RESTART_BYTES."""
    return encode(answer.model_dump(mode="json"), PLAYER_RESTART_BYTES, "player_restart_answer_too_large")


def decode_player_restart_answer(raw: bytes) -> PlayerRestartAnswer:
    """The answer `raw` encodes; ValueError("player_restart_answer") for anything else."""
    return decoded(PlayerRestartAnswer, raw, PLAYER_RESTART_BYTES, "player_restart_answer")


__all__ = [
    "APPS_COMPONENT", "APPS_LINE", "APPS_SCHEMA_MAJOR", "PLAYER_RESTART_BYTES", "PLAYER_RESTART_METHOD",
    "PLAYER_STATE_BYTES", "PLAYER_STATE_KEY", "PLAYER_STATE_RECORD", "LastRestart", "PlayerRestart",
    "PlayerRestartAnswer", "PlayerState", "RequestId", "RunId", "decode_player_restart",
    "decode_player_restart_answer", "decode_player_state", "encode_player_restart",
    "encode_player_restart_answer", "encode_player_state",
]
