"""Reboot: a Node asked to start again, by a person or by an Install, over its fleet-pipe link (decision
0038; the link: decision 0034, S4a).

Only the worker holds the Nodes' links (central/node_bus_wiring.py), and Install is written by the API
process too, so a reboot is a job on Central's queue (`queue_reboot_in`, the one way to ask): the write
that wants it publishes `RebootPi` with its ask row (kind 'reboot-asked') in its own transaction, and
the worker's `RebootPiHandler` asks the Node (contracts/node_state.py HOST_REBOOT_METHOD) through
`PiReboot`, once, and records the outcome as one `events` row (kind 'reboot'). Both bodies name the ask:
{"request_id", "reason", "by", "boot", "version"}, the outcome's also "delivered" and "outcome". The
queueing and the fold of an ask with its outcome are central/fleet/link_asks.py's, shared with Restart
Player (central/fleet/player_restart.py). Nothing here asks a Node twice: no retry, no timer.

`boot` is the Node's boot as it states it when it is asked, so an ask that reaches the Node after
another start of it reboots nothing (`already_done`). One with no boot to name (an Install of a Node
Central does not hear), or that the worker reaches only after NODE_REBOOT_SECONDS, is asked of nobody
and recorded not delivered: the Node's next boot takes its version anyway.

The progress (`NodeRebootView`, the console's StepProgress) is worked out on read, never stored, and
from one source, the Node's own statements (central/fleet/node_layers.py `node_statements_in`): asked ->
accepted -> online again, each with the time Central recorded it (the database's clock, never a Node's).
What its Player, a port or a Frame does is no part of it. `reboot_progress` is the rule: an Install ends
by it (central/infra/player_versions.py), and so does a Frame's "Getting ready".
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final, Protocol
from uuid import UUID

from central.actor import Actor
from central.db import Database, DatabaseTransactionClock
from central.fleet.device_fence import fence_in, standing_in
from central.fleet.link_asks import (
    Ask,
    AskKinds,
    Queued,
    ask_in,
    asked_at_in,
    asked_too_long_ago_in,
    asks_in,
    outcome_in,
    queue_ask_in,
)
from central.fleet.models import NodeControlError
from central.fleet.node_layers import heard_node_in, node_statements_in
from central.infra.node_links import NodeLinks
from central.infra.node_releases import notify_releases_in
from central.infra.transactions import PgTransactions, pg_connection
from central.kernel.job_types import RebootPi
from central.kernel.publishing import Publisher
from contracts.layers import NodeRebootOutcome
from contracts.models import Instant, Model
from contracts.node_state import (
    HOST_LINE,
    HOST_REBOOT_METHOD,
    NodeReboot,
    NodeState,
    decode_node_reboot_answer,
    encode_node_reboot,
)

log = logging.getLogger(__name__)

NODE_REBOOT_CALL_SECONDS: Final = 5.0   # how long the Node has to answer `reboot`
# The one limit of a reboot. Not ended this long after it was asked, it reads `late` (it changes words
# only: a later statement still ends it), and a job the worker reaches later than this is not asked.
NODE_REBOOT_SECONDS: Final = 600.0
REBOOT_ACTION: Final = "reboot"    # the `events` link action's kind
REBOOT_ASKED_ACTION: Final = "reboot-asked"   # the ask's, written with its job
REBOOT_KINDS: Final = AskKinds(asked=REBOOT_ASKED_ACTION, outcome=REBOOT_ACTION)
REBOOT_HISTORY: Final = 64         # the device read's reboot records, newest first
# The newest reboot is picked among this many: an outcome recorded after a newer ask (the worker was
# still asking the Node when the next was queued) must fold with its own ask first.
_NEWEST_AMONG: Final = 4
REASON_MAX: Final = 128            # contracts/node_state.py NodeReboot.reason
# A reboot's reason: one word (the console's `console/<date>[/<note>]`, Install's `install:<tag>`).
_REASON: Final = re.compile(rf"[A-Za-z0-9][A-Za-z0-9_.:/-]{{0,{REASON_MAX - 1}}}")
_CLOCK: Final = DatabaseTransactionClock()


class NodeRebootRefusal(StrEnum):
    """Why Central did not take a Reboot request; the console words each."""
    OUTSTANDING = "node_reboot_outstanding"          # 409: another reboot of this Node is queued (a person's or an Install's)
    NOT_HEARD = "node_not_heard"                     # 409: Central hears no Node statement, so no boot to name
    UNAVAILABLE = "node_reboot_unavailable"          # 503: Central has no job queue
    INVALID = "invalid_operator_reboot"              # 422: the body is not {"command_id": UUID, "reason": one word}
    DEVICE_UNAVAILABLE = "node_device_unavailable"   # 403: the device is not active (the device fence's code)


class PiReboot(Protocol):
    async def reboot(self, device_id: str, ask: NodeReboot) -> NodeRebootOutcome | None:
        """Ask the Node to reboot over its fleet-pipe link, once: its answer, or None when it has no
        link now, does not answer within the call's timeout, or answers what does not decode."""
        ...


class BusPiReboot:
    """PiReboot over the worker's fleet-pipe NodeLinks (built by NodeBus.pi_reboot())."""

    def __init__(self, links: NodeLinks) -> None:
        self._links = links

    async def reboot(self, device_id: str, ask: NodeReboot) -> NodeRebootOutcome | None:
        reply = await self._links.call(device_id, HOST_LINE, HOST_REBOOT_METHOD, encode_node_reboot(ask),
                                       timeout=NODE_REBOOT_CALL_SECONDS)
        if reply is None:
            return None
        try:
            return decode_node_reboot_answer(reply).outcome
        except ValueError:
            log.warning("reboot on %s: the answer does not decode", device_id)
            return None


class NoHubReboot:
    """PiReboot with no hub deployed: no Node is asked (its next boot takes its version)."""

    async def reboot(self, device_id: str, ask: NodeReboot) -> NodeRebootOutcome | None:
        return None


def _body(job: RebootPi) -> dict[str, object]:
    """What names the ask in both of its rows (`Ask.body` is the newest one's)."""
    return {"request_id": job.request_id, "reason": job.reason, "by": job.by, "boot": job.boot or None,
            "version": job.version or None}


def queue_reboot_in(conn: Any, publisher: Publisher, device_id: str, *, request_id: str, reason: str, by: Actor,
                    boot: str, version: str) -> Queued:
    """Queue the Node's reboot with its ask row in the caller's transaction: "duplicate" for a request id
    already asked of it, "outstanding" while another reboot of it is queued (nothing written in
    either case); 403 `node_device_unavailable` unless the device is active."""
    job = RebootPi(request_id=request_id, device_id=device_id, reason=reason, by=by, boot=boot, version=version)
    return queue_ask_in(conn, publisher, job, REBOOT_KINDS, device_id=device_id, request_id=request_id,
                        body=_body(job))


class RebootPiHandler:
    """Handler[RebootPi]: ask the Node through `PiReboot`, once, then record the outcome in `events`; an
    Install's outcome also wakes the look that moves installs on (`notify_releases_in`), so one not
    delivered ends at once. An ask that names no boot, or is older than NODE_REBOOT_SECONDS when the
    worker reaches it, is asked of nobody (recorded not delivered)."""

    def __init__(self, reboot: PiReboot, transactions: PgTransactions) -> None:
        self._reboot = reboot
        self._transactions = transactions

    async def handle(self, job: RebootPi) -> None:
        outcome = None
        if not job.boot:
            log.warning("reboot %s on %s (%s, by %s): no boot of it is stated, the Node is not asked",
                        job.request_id, job.device_id, job.reason, job.by)
        elif await asyncio.to_thread(self._too_late, job):
            log.warning("reboot %s on %s (%s, by %s): reached too late, the Node is not asked",
                        job.request_id, job.device_id, job.reason, job.by)
        else:
            outcome = await self._reboot.reboot(
                job.device_id, NodeReboot(request_id=job.request_id, boot=job.boot, reason=job.reason))
        log.info("reboot %s on %s (%s, by %s): %s", job.request_id, job.device_id, job.reason, job.by,
                 "not delivered" if outcome is None else outcome.value)
        await asyncio.to_thread(self._record, job, outcome)

    def _too_late(self, job: RebootPi) -> bool:
        with self._transactions.begin() as tx:
            return asked_too_long_ago_in(pg_connection(tx), job.device_id, REBOOT_KINDS, job.request_id,
                                         NODE_REBOOT_SECONDS)

    def _record(self, job: RebootPi, outcome: NodeRebootOutcome | None) -> None:
        with self._transactions.begin() as tx:
            conn = pg_connection(tx)
            outcome_in(conn, job.device_id, REBOOT_KINDS, _body(job), outcome)
            if job.version:
                notify_releases_in(conn)


# -- the progress, worked out on read -----------------------------------------------------------


class RebootStepName(StrEnum):
    """The three steps of a reboot, in order."""
    ASKED = "asked"
    ACCEPTED = "accepted"
    ONLINE_AGAIN = "online_again"


class RebootStateName(StrEnum):
    IN_PROGRESS = "in_progress"
    LATE = "late"            # in progress for longer than NODE_REBOOT_SECONDS: it may still end
    DONE = "done"            # the Node states another boot (an Install's: of its version)
    FAILED = "failed"        # `failure` says why


class RebootFailure(StrEnum):
    """Why a reboot failed; the console words each."""
    NOT_DELIVERED = "not_delivered"                 # the Node was not asked, or did not answer
    REBOOT_NOT_POSSIBLE = "reboot_not_possible"     # it could not begin a reboot on this boot
    OTHER_VERSION = "other_version"                 # it started again, on another version than its Install's


class RebootStepView(Model):
    """One step and when Central recorded it (None: not reached, or not known)."""
    step: RebootStepName
    at: Instant | None


class NodeRebootView(Model):
    """One reboot: who asked and why, the version an Install's was to bring (None: a person's reboot),
    how it stands, and its three steps in order."""
    request_id: str
    by: str
    reason: str
    version: str | None
    state: RebootStateName
    failure: RebootFailure | None
    steps: tuple[RebootStepView, ...]


class NodeRebootsView(Model):
    """The device read of Reboot: the Node's newest reboot still kept, None when there is none."""
    reboot: NodeRebootView | None


@dataclass(frozen=True, slots=True)
class StatedNode:
    """One statement of the Node and when Central recorded it."""
    at: float
    node: NodeState


def _answer_refuses(outcome: Mapping[str, Any]) -> RebootFailure | None:
    """Why a recorded outcome starts nothing; None when the Node is to start again."""
    if outcome.get("delivered") is not True:
        return RebootFailure.NOT_DELIVERED
    if outcome.get("outcome") == NodeRebootOutcome.REBOOT_NOT_POSSIBLE:
        return RebootFailure.REBOOT_NOT_POSSIBLE
    return None


def _not_taken(ask: Ask) -> RebootFailure | None:
    """Why the Node will not start again for `ask`; None while it was not asked yet, or is to. A body
    with no boot names no start of the Node: it was not asked."""
    if ask.body.get("boot") is None:
        return RebootFailure.NOT_DELIVERED
    return None if ask.outcome is None else _answer_refuses(ask.outcome)


def reboot_progress(ask: Ask, statements: Sequence[StatedNode], *, now: float) -> NodeRebootView:
    """PURE. The one rule of a reboot's progress. `statements`: what the Node stated since the ask,
    oldest first. The ask's boot and version are in `ask.body`.

    An ask the Node did not take ends there. Else the first statement of another boot than the ask's
    ends it, whatever the Node answered (`already_done` and `already_rebooting` wait for that statement
    as `accepted` does), so a reboot days later changes nothing: `done`, or `other_version` when the ask
    names a version and the statement another. Nothing that ended it NODE_REBOOT_SECONDS after the
    ask: `late`, until a statement does."""
    version, failure, again = ask.body.get("version"), _not_taken(ask), None
    accepted = ask.answered_at if failure is None else None
    if failure is None:
        again = next((each for each in statements if each.node.boot != ask.body["boot"]), None)
        if again is not None:
            accepted = again.at if accepted is None else accepted     # a step nothing recorded
            if version is not None and again.node.version != version:
                failure = RebootFailure.OTHER_VERSION
    if failure is not None:
        state = RebootStateName.FAILED
    elif again is not None:
        state = RebootStateName.DONE
    else:
        state = RebootStateName.LATE if now - ask.requested_at > NODE_REBOOT_SECONDS else RebootStateName.IN_PROGRESS
    times = ((RebootStepName.ASKED, ask.requested_at), (RebootStepName.ACCEPTED, accepted),
             (RebootStepName.ONLINE_AGAIN, None if again is None else again.at))
    return NodeRebootView(request_id=ask.request_id, by=str(ask.body.get("by")), reason=str(ask.body.get("reason")),
                          version=version, state=state, failure=failure,
                          steps=tuple(RebootStepView(step=step, at=at) for step, at in times))


def _progress_in(conn: Any, device_id: str, ask: Ask) -> NodeRebootView:
    """`ask` of `device_id` now (the database's clock)."""
    statements = [StatedNode(at, node) for at, node in node_statements_in(conn, device_id, ask.requested_at)]
    return reboot_progress(ask, statements, now=_CLOCK.now_in(conn))


def newest_reboot_in(conn: Any, device_id: str) -> NodeRebootsView:
    """`device_id`'s newest reboot still kept, a person's or an Install's, with its progress now."""
    asks = asks_in(conn, device_id, REBOOT_KINDS, None, _NEWEST_AMONG)
    return NodeRebootsView(reboot=_progress_in(conn, device_id, asks[0]) if asks else None)


def reboot_in(conn: Any, device_id: str, request_id: str) -> NodeRebootView | None:
    """The reboot `request_id` of `device_id` with its progress now; None when it is no longer kept."""
    ask = ask_in(conn, device_id, REBOOT_KINDS, request_id)
    return None if ask is None else _progress_in(conn, device_id, ask)


# The devices a reboot was asked of since a time (one `%s` each for the ask's kind and the time).
_ASKED_SINCE_SQL: Final = ("SELECT DISTINCT device_id FROM events WHERE kind = 'link-action' AND body->>'kind' = %s "
                           "AND recorded_at >= %s")


def reboots_under_way_in(conn: Any) -> frozenset[str]:
    """The devices whose newest reboot is in progress now, in the caller's transaction, without the
    queue's read (a Frame's status, central/infra/frame_status_store.py). One asked longer ago than
    NODE_REBOOT_SECONDS is late at best, so only the devices asked since are read."""
    asked = conn.execute(_ASKED_SINCE_SQL, (REBOOT_ASKED_ACTION, _CLOCK.now_in(conn) - NODE_REBOOT_SECONDS)).fetchall()
    newest = {row["device_id"]: newest_reboot_in(conn, row["device_id"]).reboot for row in asked}
    return frozenset(device_id for device_id, reboot in newest.items()
                     if reboot is not None and reboot.state is RebootStateName.IN_PROGRESS)


# -- a person's reboot --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OperatorReboot:
    """The operator's reboot body: {"command_id": UUID, "reason": one word}."""

    command_id: UUID
    reason: str

    def __post_init__(self) -> None:
        if type(self.command_id) is not UUID:
            raise ValueError(NodeRebootRefusal.INVALID.value)
        if not isinstance(self.reason, str) or _REASON.fullmatch(self.reason) is None:
            raise ValueError(NodeRebootRefusal.INVALID.value)


def parse_operator_reboot(value: object) -> OperatorReboot:
    """The body as strict JSON gave it, exactly its two fields; ValueError for anything else."""
    if not isinstance(value, dict) or set(value) != {"command_id", "reason"} \
            or not isinstance(value["command_id"], str):
        raise ValueError(NodeRebootRefusal.INVALID.value)
    try:
        command_id = UUID(value["command_id"])
    except ValueError as exc:
        raise ValueError(NodeRebootRefusal.INVALID.value) from exc
    return OperatorReboot(command_id, value["reason"])


class OperatorReboots:
    """A person's reboot of one Node: the `RebootPi` job deferred with its ask row, and the read of its
    progress."""

    def __init__(self, db: Database, publisher: Publisher | None) -> None:
        self._db = db
        self._publisher = publisher

    def request_operator_reboot(self, device_id: str, request: OperatorReboot, *, by: Actor) -> dict:
        """Queue the reboot of the boot the Node states now: {"duplicate": True} for a command id already
        asked of this device; else a `NodeRebootRefusal` (the class has each one's reason and status)."""
        if self._publisher is None:
            raise NodeControlError(NodeRebootRefusal.UNAVAILABLE.value, 503)
        request_id = str(request.command_id)
        with self._db.transaction() as conn:
            fence_in(conn, device_id, "act").generation()
            if asked_at_in(conn, device_id, REBOOT_KINDS, request_id) is not None:
                return {"duplicate": True}
            node = heard_node_in(conn, device_id)
            if node is None:
                raise NodeControlError(NodeRebootRefusal.NOT_HEARD.value, 409)
            queued = queue_reboot_in(conn, self._publisher, device_id, request_id=request_id, reason=request.reason,
                                     by=by, boot=node.boot, version="")
            if queued == "outstanding":
                raise NodeControlError(NodeRebootRefusal.OUTSTANDING.value, 409)
        return {"duplicate": queued == "duplicate"}

    def newest(self, device_id: str) -> NodeRebootsView:
        """The Node's newest reboot and its progress, under one read-only snapshot (no lock); 403
        `node_device_unavailable` unless the device is active, as the device read."""
        with self._db.read_snapshot() as conn:
            standing_in(conn, device_id).active_generation()
            return newest_reboot_in(conn, device_id)


def reboot_records_in(conn: Any, device_id: str) -> list[dict]:
    """The device's reboots, newest first: each ask folded with its outcome by `request_id`
    (`asks_in`; `command_id`, `reason`, `by`, `requested_at`, `delivered`: true asked and to
    be done, false not delivered or not possible, None not run yet; `answered_at` the outcome's time;
    `outstanding`: not run and its job still queued or running)."""
    probe = RebootPi(request_id="read", device_id=device_id, reason="read", by="central", boot="", version="")
    return [{"command_id": ask.request_id, "reason": ask.body.get("reason"), "by": ask.body.get("by"),
             "requested_at": ask.requested_at,
             "delivered": None if ask.outcome is None else _answer_refuses(ask.outcome) is None,
             "answered_at": ask.answered_at, "outstanding": ask.outstanding}
            for ask in asks_in(conn, device_id, REBOOT_KINDS, probe, REBOOT_HISTORY)]


__all__ = [
    "NODE_REBOOT_SECONDS", "REASON_MAX", "REBOOT_ACTION", "REBOOT_ASKED_ACTION", "BusPiReboot", "NoHubReboot",
    "NodeRebootRefusal", "NodeRebootView", "NodeRebootsView", "OperatorReboot", "OperatorReboots", "PiReboot",
    "RebootFailure", "RebootPiHandler", "RebootStateName", "RebootStepName", "RebootStepView", "StatedNode",
    "newest_reboot_in", "parse_operator_reboot", "queue_reboot_in", "reboot_in", "reboot_progress",
    "reboot_records_in", "reboots_under_way_in",
]
