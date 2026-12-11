"""Restart Player: a person's restart of one Node's Player, asked of the program that starts it over
the Node's fleet-pipe link (decision 0038; never repeated: decision 0036, O1).

It is a job, as a Node's reboot is (central/fleet/pi_reboot.py; the queueing and the fold of an ask
with its outcome are central/fleet/link_asks.py's, shared with it). The route fences the device, reads
the boot and the run the Player states now (409 `node_player_not_heard` when Central does not hear the
Node: there is none to name), defers `RestartPlayer` with them and the console's request id, and
writes an ask row (kind 'player-restart-asked') in that transaction; the worker's
`RestartPlayerHandler` asks the Node (contracts/node_player.py PLAYER_RESTART_METHOD) through
`PlayerRestarter`, once, and records the outcome as one `events` row (kind 'player-restart'). Both
bodies name the ask: {"request_id", "by", "boot", "run"}, the outcome's also "delivered" and
"outcome". Nothing here asks a Node twice: no retry, no timer. A second request while one is queued is
refused (409). Because the ask names its run, one that reaches the Node after that run ended, or after
a reboot, starts nothing (`already_done`). One the worker reaches only after PLAYER_RESTART_SECONDS
(its queue was stalled, or it was stopped) is not carried out: nobody is watching by then, so no Node
is asked and it is recorded not delivered.

The progress (`PlayerRestartView`, the console's StepProgress) is worked out on read, never stored,
and from one source: the Player's own statements (`PlayerState`), each change recorded in `events`
(`apps.record.player`), the line's key standing in for one whose record was lost. asked -> stopped ->
starting up -> running, each with the time Central recorded it (the database's clock, never a
Node's). A picture on a Frame is no part of it: a Player with no screen restarts to Running too.
`restart_progress` is the rule. The read answers the Node's newest restart only.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final, Protocol
from uuid import UUID

from central.actor import Actor
from central.db import Database, DatabaseTransactionClock
from central.fleet.device_fence import fence_in, standing_in
from central.fleet.link_asks import Ask, AskKinds, asked_at_in, asks_in, queue_ask_in
from central.fleet.models import NodeControlError
from central.fleet.node_layers import heard_player_in, kept_player_in
from central.infra.events import link_action_in
from central.infra.node_links import NodeLinks
from central.infra.transactions import PgTransactions, pg_connection
from central.kernel.job_types import RestartPlayer
from central.kernel.publishing import Publisher
from contracts.layers import PlayerRestartOutcome, PlayerRestartStep, PlayerWord
from contracts.models import Instant, Model
from contracts.node_link import Pipe
from contracts.node_player import (
    APPS_LINE,
    PLAYER_RESTART_METHOD,
    PLAYER_STATE_RECORD,
    PlayerRestart,
    PlayerState,
    decode_player_restart_answer,
    decode_player_state,
    encode_player_restart,
)

log = logging.getLogger(__name__)

# Where Restart Player is asked (POST) and its progress read (GET): the one home of the address
# (central/fleet/node_routes.py mounts it; central/home_routes.py names it for a Frame's `can`).
PLAYER_RESTARTS_PATH: Final = "/v1/operator/node/devices/{device_id}/player-restarts"
PLAYER_RESTART_CALL_SECONDS: Final = 5.0          # how long the Node has to answer `restart`
# Not ended this long after it was asked, a restart reads `late`: the old run's stop may take its whole
# timeout (appliance/apps/stop_linux.py, 30 s) and the new one then starts. It changes words only (a
# later statement still ends the ask), and it stops a job the worker reaches later than this.
PLAYER_RESTART_SECONDS: Final = 180.0
PLAYER_RESTART_KINDS: Final = AskKinds(asked="player-restart-asked", outcome="player-restart")
# The newest restart is picked among this many: an outcome recorded after a newer ask (the worker
# was still asking the Node when the next request was queued) must fold with its own ask first.
_NEWEST_AMONG: Final = 4
_RECORD_SUBJECT: Final = f"{APPS_LINE}.{PLAYER_STATE_RECORD}"
_CLOCK: Final = DatabaseTransactionClock()


class PlayerRestartRefusal(StrEnum):
    """Why Central did not take a Restart Player request; the console words each."""
    OUTSTANDING = "node_player_restart_outstanding"   # 409: another restart of this Node's Player is queued
    NOT_HEARD = "node_player_not_heard"               # 409: Central hears no Player there, so no boot or run to name
    UNAVAILABLE = "node_player_restart_unavailable"   # 503: Central has no job queue
    INVALID = "invalid_operator_player_restart"       # 422: the body is not {"request_id": UUID}
    DEVICE_UNAVAILABLE = "node_device_unavailable"    # 403: the device is not active (the device fence's code)


class PlayerRestarter(Protocol):
    async def restart(self, device_id: str, ask: PlayerRestart) -> PlayerRestartOutcome | None:
        """Ask the Node to restart its Player over its fleet-pipe link, once: its answer, or None when
        the Node has no link now, does not answer within the call's timeout, or answers what does not
        decode."""
        ...


class BusPlayerRestart:
    """PlayerRestarter over the worker's fleet-pipe NodeLinks (built by NodeBus.player_restart())."""

    def __init__(self, links: NodeLinks) -> None:
        self._links = links

    async def restart(self, device_id: str, ask: PlayerRestart) -> PlayerRestartOutcome | None:
        reply = await self._links.call(device_id, APPS_LINE, PLAYER_RESTART_METHOD, encode_player_restart(ask),
                                       timeout=PLAYER_RESTART_CALL_SECONDS)
        if reply is None:
            return None
        try:
            return decode_player_restart_answer(reply).outcome
        except ValueError:
            log.warning("player restart on %s: the answer does not decode", device_id)
            return None


class NoHubPlayerRestart:
    """PlayerRestarter with no hub deployed: no Node is asked."""

    async def restart(self, device_id: str, ask: PlayerRestart) -> PlayerRestartOutcome | None:
        return None


def _body(job: RestartPlayer) -> dict[str, object]:
    """What names the ask in both of its rows (`Ask.body` is the newest one's)."""
    return {"request_id": job.request_id, "by": job.by, "boot": job.boot, "run": job.run or None}


class RestartPlayerHandler:
    """Handler[RestartPlayer]: ask the Node through `PlayerRestarter`, once, then record the outcome
    in `events`. A request older than PLAYER_RESTART_SECONDS when the worker reaches it is not asked
    of the Node at all (recorded not delivered)."""

    def __init__(self, restarter: PlayerRestarter, transactions: PgTransactions) -> None:
        self._restarter = restarter
        self._transactions = transactions

    async def handle(self, job: RestartPlayer) -> None:
        if await asyncio.to_thread(self._too_late, job):
            log.warning("player restart %s on %s (by %s): reached too late, the Node is not asked",
                        job.request_id, job.device_id, job.by)
            outcome = None
        else:
            outcome = await self._restarter.restart(
                job.device_id, PlayerRestart(request_id=job.request_id, boot=job.boot, run=job.run or None))
        log.info("player restart %s on %s (by %s): %s", job.request_id, job.device_id, job.by,
                 "not delivered" if outcome is None else outcome.value)
        await asyncio.to_thread(self._record, job, outcome)

    def _too_late(self, job: RestartPlayer) -> bool:
        """Whether the request was asked more than PLAYER_RESTART_SECONDS ago, on the database's clock
        (the ask row's); a job with no ask row has no age."""
        with self._transactions.begin() as tx:
            conn = pg_connection(tx)
            asked_at = asked_at_in(conn, job.device_id, PLAYER_RESTART_KINDS, job.request_id)
            return asked_at is not None and _CLOCK.now_in(conn) - asked_at > PLAYER_RESTART_SECONDS

    def _record(self, job: RestartPlayer, outcome: PlayerRestartOutcome | None) -> None:
        with self._transactions.begin() as tx:
            link_action_in(pg_connection(tx), job.device_id, Pipe.FLEET, PLAYER_RESTART_KINDS.outcome,
                           {**_body(job), "delivered": outcome is not None,
                            "outcome": None if outcome is None else outcome.value})


# -- the progress, worked out on read -----------------------------------------------------------


class RestartStepName(StrEnum):
    """The four steps of a restart, in order."""
    ASKED = "asked"
    STOPPED = "stopped"
    STARTING_UP = "starting_up"
    RUNNING = "running"


class RestartStateName(StrEnum):
    IN_PROGRESS = "in_progress"
    LATE = "late"            # in progress for longer than PLAYER_RESTART_SECONDS: it may still end
    DONE = "done"            # the Player that follows the run asked of is Running
    FAILED = "failed"        # `failure` says why


class RestartFailure(StrEnum):
    """Why a restart failed; the console words each."""
    NOT_DELIVERED = "not_delivered"                     # the Node did not answer, or was reached too late to ask
    ANOTHER_IN_PROGRESS = "another_in_progress"         # the Node was already restarting it for another request
    PLAYER_NOT_PREPARED = "player_not_prepared"         # its software is not ready to start
    COULD_NOT_STOP = "could_not_stop"                   # the old run did not stop; nothing was started
    COULD_NOT_START = "could_not_start"                 # the old run was stopped and the start failed
    NEW_RUN_STOPPED = "new_run_stopped"                 # it was started and ended
    NEW_RUN_NOT_RESPONDING = "new_run_not_responding"   # it was started and does not answer
    NODE_REBOOTED = "node_rebooted"                     # the Node started again: the run asked of is gone


class RestartStepView(Model):
    """One step and when Central recorded it (None: not reached, or not known)."""
    step: RestartStepName
    at: Instant | None


class PlayerRestartView(Model):
    """One restart: who asked, how it stands, and its four steps in order."""
    request_id: str
    by: str
    state: RestartStateName
    failure: RestartFailure | None
    steps: tuple[RestartStepView, ...]


class PlayerRestartsView(Model):
    """The device read of Restart Player: the Node's newest restart still kept, None when there is none."""
    restart: PlayerRestartView | None


@dataclass(frozen=True, slots=True)
class Stated:
    """One statement of the Player and when Central recorded it."""
    at: float
    player: PlayerState


# The Node did not take the ask: its answer ends it, and nothing the Player states is this ask's.
_REFUSED: Final[Mapping[PlayerRestartOutcome, RestartFailure]] = {
    PlayerRestartOutcome.ANOTHER_IN_PROGRESS: RestartFailure.ANOTHER_IN_PROGRESS,
    PlayerRestartOutcome.PLAYER_NOT_PREPARED: RestartFailure.PLAYER_NOT_PREPARED}
# How the new run's word ends the ask (None: done). Starting up and Can't tell end nothing.
_ENDS: Final[Mapping[PlayerWord, RestartFailure | None]] = {
    PlayerWord.RUNNING: None, PlayerWord.NOT_RESPONDING: RestartFailure.NEW_RUN_NOT_RESPONDING,
    PlayerWord.STOPPED: RestartFailure.NEW_RUN_STOPPED}


def _not_taken(ask: Ask) -> RestartFailure | None:
    """Why the Node did not take `ask`; None while it was not asked yet, or took it."""
    if ask.outcome is None:
        return None
    if ask.outcome.get("delivered") is not True:
        return RestartFailure.NOT_DELIVERED
    return _REFUSED.get(PlayerRestartOutcome(str(ask.outcome.get("outcome"))))


def restart_progress(ask: Ask, statements: Sequence[Stated], *, now: float) -> PlayerRestartView:
    """PURE. The one rule of a restart's progress. `statements`: what the Player stated since the ask,
    oldest first. The ask's boot and run are in `ask.body`.

    An ask the Node did not take ends there. Else the first statement that ends it does, so what the
    new run does later, or a reboot days later, changes nothing:

    - of another boot: the Node rebooted;
    - of this ask's restart (`last_restart` names it): `could_not_stop` and `could_not_start` end it;
      once started, the new run's word does;
    - of another run than the one asked of (the Node answered `already_done`: that run had ended):
      that run's word;
    - of the run asked of: nothing, whatever it says. It is the one the person asked to end.

    Nothing that ended it PLAYER_RESTART_SECONDS after the ask: `late`, until a statement does."""
    stopped = starting = running = None
    failure = _not_taken(ask)
    if failure is None:
        for stated in statements:
            player, restart = stated.player, stated.player.last_restart
            if player.boot != ask.body.get("boot"):
                failure = RestartFailure.NODE_REBOOTED
                break
            if restart is not None and restart.request_id == ask.request_id:
                if restart.step is PlayerRestartStep.COULD_NOT_STOP:
                    failure = RestartFailure.COULD_NOT_STOP
                    break
                stopped = stated.at if stopped is None else stopped
                if restart.step is PlayerRestartStep.COULD_NOT_START:
                    failure = RestartFailure.COULD_NOT_START
                    break
                if restart.step is PlayerRestartStep.STOPPED:
                    continue
                starting = stated.at if starting is None else starting
            elif player.run == ask.body.get("run"):
                continue
            if player.state in _ENDS:
                failure = _ENDS[player.state]
                if failure is None:
                    running = stated.at
                    starting = running if starting is None else starting     # a step nothing recorded
                    stopped = starting if stopped is None else stopped
                break
    if failure is not None:
        state = RestartStateName.FAILED
    elif running is not None:
        state = RestartStateName.DONE
    else:
        state = (RestartStateName.LATE if now - ask.requested_at > PLAYER_RESTART_SECONDS
                 else RestartStateName.IN_PROGRESS)
    times = ((RestartStepName.ASKED, ask.requested_at), (RestartStepName.STOPPED, stopped),
             (RestartStepName.STARTING_UP, starting), (RestartStepName.RUNNING, running))
    return PlayerRestartView(request_id=ask.request_id, by=str(ask.body.get("by")), state=state, failure=failure,
                             steps=tuple(RestartStepView(step=step, at=at) for step, at in times))


# The device's records of the Player's statements since a time (one `%s` each for the device, the
# record's subject and the time).
_STATEMENTS_SQL: Final = ("SELECT data, recorded_at FROM events WHERE kind = 'record' AND device_id = %s "
                          "AND subject = %s AND recorded_at >= %s ORDER BY recorded_at, id")


def _statements_in(conn: Any, device_id: str, since: float) -> list[Stated]:
    """The Player's statements recorded since `since`, oldest first (one that does not decode is
    skipped), and the line's key when no record holds its value."""
    statements = []
    for row in conn.execute(_STATEMENTS_SQL, (device_id, _RECORD_SUBJECT, since)).fetchall():
        try:
            statements.append(Stated(float(row["recorded_at"]), decode_player_state(bytes(row["data"] or b""))))
        except ValueError:
            log.warning("player statement of %s not decoded", device_id)
    kept = kept_player_in(conn, device_id)
    if kept is not None and all(each.player != kept[1] for each in statements):
        statements.append(Stated(*kept))
        statements.sort(key=lambda each: each.at)
    return statements


@dataclass(frozen=True, slots=True)
class OperatorPlayerRestart:
    """The operator's Restart Player body: {"request_id": UUID}, so a double tap is one request."""

    request_id: UUID

    def __post_init__(self) -> None:
        if type(self.request_id) is not UUID:
            raise ValueError(PlayerRestartRefusal.INVALID.value)


def parse_operator_player_restart(value: object) -> OperatorPlayerRestart:
    """The body as strict JSON gave it, exactly its one field; ValueError for anything else."""
    if not isinstance(value, dict) or set(value) != {"request_id"} or not isinstance(value["request_id"], str):
        raise ValueError(PlayerRestartRefusal.INVALID.value)
    try:
        return OperatorPlayerRestart(UUID(value["request_id"]))
    except ValueError as exc:
        raise ValueError(PlayerRestartRefusal.INVALID.value) from exc


class OperatorPlayerRestarts:
    """The operator's Restart Player of one Node: the `RestartPlayer` job deferred with its ask row,
    and the read of its progress."""

    def __init__(self, db: Database, publisher: Publisher | None) -> None:
        self._db = db
        self._publisher = publisher

    def request(self, device_id: str, request: OperatorPlayerRestart, *, by: Actor) -> dict:
        """Queue the restart of the run the Player states now: {"duplicate": True} for a request id
        already asked of this device; else a `PlayerRestartRefusal` (the class has each one's reason
        and status)."""
        if self._publisher is None:
            raise NodeControlError(PlayerRestartRefusal.UNAVAILABLE.value, 503)
        request_id = str(request.request_id)
        with self._db.transaction() as conn:
            fence_in(conn, device_id, "act").generation()
            if asked_at_in(conn, device_id, PLAYER_RESTART_KINDS, request_id) is not None:
                return {"duplicate": True}
            player = heard_player_in(conn, device_id)
            if player is None:
                raise NodeControlError(PlayerRestartRefusal.NOT_HEARD.value, 409)
            job = RestartPlayer(request_id=request_id, device_id=device_id, by=by, boot=player.boot,
                                run=player.run or "")
            queued = queue_ask_in(conn, self._publisher, job, PLAYER_RESTART_KINDS, device_id=device_id,
                                  request_id=request_id, outstanding=PlayerRestartRefusal.OUTSTANDING.value,
                                  body=_body(job))
        return {"duplicate": not queued}

    def newest(self, device_id: str) -> PlayerRestartsView:
        """The Node's newest restart and its progress, under one read-only snapshot (no lock); 403
        `node_device_unavailable` unless the device is active, as the device read."""
        with self._db.read_snapshot() as conn:
            standing_in(conn, device_id).active_generation()
            return newest_restart_in(conn, device_id)


def newest_restart_in(conn: Any, device_id: str) -> PlayerRestartsView:
    """`device_id`'s newest restart still kept, with its progress now (the database's clock)."""
    probe = RestartPlayer(request_id="read", device_id=device_id, by="central", boot="read", run="")
    asks = asks_in(conn, device_id, PLAYER_RESTART_KINDS, probe, _NEWEST_AMONG)
    if not asks:
        return PlayerRestartsView(restart=None)
    ask = asks[0]
    return PlayerRestartsView(restart=restart_progress(ask, _statements_in(conn, device_id, ask.requested_at),
                                                       now=_CLOCK.now_in(conn)))


__all__ = [
    "PLAYER_RESTARTS_PATH", "PLAYER_RESTART_KINDS", "PLAYER_RESTART_SECONDS", "BusPlayerRestart", "NoHubPlayerRestart",
    "OperatorPlayerRestart", "OperatorPlayerRestarts", "PlayerRestartRefusal", "PlayerRestartView", "PlayerRestarter",
    "PlayerRestartsView", "RestartFailure", "RestartPlayerHandler", "RestartStateName", "RestartStepName",
    "RestartStepView", "Stated", "newest_restart_in", "parse_operator_player_restart", "restart_progress",
]
