"""The facts the app broker's node feed gives the health judge (decision 0038).

The broker (`appliance.apps.broker_runner.BrokerLoop`) writes them and the judge
(`appliance.health.judge`) reads them; neither imports the other, so the kinds and value shapes
live here, the lowest layer both reach. Stdlib and contracts/layers.py only.

- PLAYER_STATED: the Player as the broker states it on its bus line (`appliance.apps.player_state`
  judges it; contracts/node_player.py `PlayerState`): its word, why it is stopped, its notes, the launch's run, kept
  once the run has ended so a reader can tell which run a card is about, and since when the Player
  has been stopped or not responding (`since_ms`, on the Node's boot clock
  `appliance.kernel.clock.boottime_ms`, the clock the judge reads). A key of every page of the
  broker's feed, whole and current at the reply, and never a one-time event: a reader that starts
  again, or whose read had a gap, takes the truth from its next page, that time included, and a
  broker that starts again states a dead or frozen run as before (issue #137). The judge maps it to
  a card and judges nothing about the Player (decision 0038).
- `app_observation_failed`: the broker could not observe the app's unit (a driver fault, say a
  unit failed with its main process still set); reported once per reason while it lasts, and the
  broker observes again on a backoff (`appliance.apps.broker_runner.OBSERVATION_BACKOFF_MS`),
  never exiting over it.
- `app_frames_black`: the Player's own statement, on its probe channel, of which of its Outputs
  are black while content is wanted and why (the channel's run, not the Player's word for it).

The broker also tells Display which run is current (decision 0034, S4b part 4): one `app_run`
packet (`AppRunOp`) on Display's root-only ingress (`appliance.kernel.display_paths.INGRESS_SOCKET`),
sent by `appliance.apps.display_runs.DisplayRuns` and read by `appliance.display_host.runner`. The
op's name and value shape live here, with the Player's uid both contexts name, and its unit, which HostCore
names too (appliance/host/node_health.py).
"""
from __future__ import annotations

from typing import Final, TypedDict

from contracts.layers import PlayerNote, PlayerStopped, PlayerWord

APP_OBSERVATION_FAILED: Final = "app_observation_failed"
APP_FRAMES_BLACK: Final = "app_frames_black"
APP_RUN_OP: Final = "app_run"       # the broker's current run, on Display's ingress
PLAYER_STATED: Final = "player_stated"  # the Player as stated: a key of every page
PLAYER_UID: Final = 10004           # the Player's uid (debian sysusers pw-player): its unit's User=, Display's grant
PLAYER_UNIT: Final = "photo-wall-node-player.service"   # the transient unit the app broker starts it as


class RunDocument(TypedDict):
    """`appliance.apps.probe.AppRunKey.document()`: the run the fact is about."""

    invocation_id: str
    pid: int
    start_ticks: int
    app_epoch: int


RUN_FIELDS: Final = {"invocation_id": str, "pid": int, "start_ticks": int, "app_epoch": int}


def run_document(value: object) -> RunDocument | None:
    """A copy of `value` when it is a RunDocument; None for anything else."""
    if (type(value) is not dict or set(value) != set(RUN_FIELDS)
            or any(type(value[name]) is not kind for name, kind in RUN_FIELDS.items())):
        return None
    return dict(value)


class AppRunOp(TypedDict):
    """The `app_run` ingress packet: the broker's current run (`RunDocument`), None when no run is
    current. Display holds the last one it accepted; a new controller is told again."""

    op: str
    run: RunDocument | None


class PlayerStated(TypedDict):
    """PLAYER_STATED: a contracts/layers.py PlayerWord value, why a Stopped Player has no run (a
    PlayerStopped value; None for any other word), its PlayerNote values, the launch's
    last run, also once it has ended (None before the boot's first launch), and the boot-clock ms
    at which the evidence of Stopped or Not responding began (None for any other word, or unknown)."""

    state: str
    why: str | None
    notes: list[str]
    run: RunDocument | None
    since_ms: int | None


def player_stated(value: object) -> PlayerStated:
    """`value` as a PlayerStated; ValueError("player_stated") for anything else."""
    if (type(value) is not dict or set(value) != {"state", "why", "notes", "run", "since_ms"}
            or type(value["notes"]) is not list
            or (value["run"] is not None and run_document(value["run"]) is None)
            or (value["since_ms"] is not None and (type(value["since_ms"]) is not int or value["since_ms"] < 0))):
        raise ValueError("player_stated")
    try:
        stopped = PlayerWord(value["state"]) is PlayerWord.STOPPED
        if stopped != (value["why"] is not None):
            raise ValueError
        if stopped:
            PlayerStopped(value["why"])
        notes = [PlayerNote(note) for note in value["notes"]]
    except ValueError:
        raise ValueError("player_stated") from None
    if len(set(notes)) != len(notes):
        raise ValueError("player_stated")
    return {"state": value["state"], "why": value["why"], "notes": list(value["notes"]), "run": value["run"],
            "since_ms": value["since_ms"]}


class AppObservationFailedValue(TypedDict):
    """The value of `app_observation_failed`: the driver's fault code (its ValueError's text)."""

    reason: str


class FrameBlackFact(TypedDict):
    """One Output named by `app_frames_black`: `cause` is a `FrameBlackCause` value."""

    output: str
    cause: str


class AppFramesBlackValue(TypedDict):
    """The value of `app_frames_black`: every Output the run states black; empty, none is."""

    run: RunDocument
    frames: list[FrameBlackFact]


__all__ = ["APP_FRAMES_BLACK", "APP_OBSERVATION_FAILED", "APP_RUN_OP", "PLAYER_STATED", "PLAYER_UID", "PLAYER_UNIT",
           "RUN_FIELDS", "AppFramesBlackValue", "AppObservationFailedValue", "AppRunOp", "FrameBlackFact", "PlayerStated",
           "RunDocument", "player_stated", "run_document"]
