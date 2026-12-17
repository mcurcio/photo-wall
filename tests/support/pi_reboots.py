"""A Node's reboots for tests (decision 0038): the Node online and what it states of itself, the
operator's ask as Central's route makes it, and the worker's run of the queued `RebootPi` through the real
`RebootPiHandler` with a recording `PiReboot`. Seeding goes through Central's own owners
(central/fleet/pi_reboot.py, the link store), never raw rows."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

from runtime_fakes import apply_procrastinate_schema

from central.actor import Actor
from central.db import Database, ProcessTransactionClock
from central.fleet.node_bus_presence import record_hub_reachable_in, record_presence_in
from central.fleet.pi_reboot import (
    OperatorReboot,
    OperatorReboots,
    RebootPiHandler,
    queue_reboot_in,
)
from central.infra.asset_records import PgAssetRecords
from central.infra.job_queue import pending_in
from central.infra.outcomes import JobOutcomes
from central.infra.publisher import ProcrastinatePublisher
from central.infra.transactions import PgTransactions
from central.kernel.job_types import RebootPi
from contracts.layers import CANT_TELL, NodeRebootOutcome, NodeWrong
from contracts.node_link import Pipe
from contracts.node_state import (
    HOST_LINE,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    NodeReboot,
    NodeState,
    encode_node_state,
)
from contracts.time import Clock
from nodeapi.buffers import state_prefix, state_stream
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read
from support.node_statements import link_commits, link_reached

BOOT, NEXT_BOOT = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"


def off_thread(call, *args, **kwargs):
    """Run the coroutine function `call` on its own thread, as the worker's loop is: a caller may
    already run a loop (Playwright's)."""
    with ThreadPoolExecutor(1) as worker:
        return worker.submit(lambda: asyncio.run(call(*args, **kwargs))).result(30)


class StatingNode:
    """An enrolled Node online to Central, and what it states of itself, committed by the real link
    store as the worker's NodeLink commits it (`judges`: the worker's, by stream)."""

    def __init__(self, db: Database, clock: Clock, serial: str, device_id: str, *, judges=None) -> None:
        self._db, self._judges = db, judges or {}
        self._serial, self._seq = serial, 1000       # past any seq a test commits on this line itself
        with db.transaction() as conn:
            record_presence_in(conn, {device_id: True}, 1.0)
            record_hub_reachable_in(conn, True, times=ProcessTransactionClock(clock))
            conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
        link_reached(db, serial, Pipe.FLEET, {state_stream(HOST_LINE): "epoch"})

    def states(self, boot: str = BOOT, version: str = "v2.1.0", *, wrong: NodeWrong = CANT_TELL, record: bool = True,
               key: bool = True) -> None:
        """A record of the change, and the key."""
        self._seq += 1
        value, token = encode_node_state(NodeState(serial=self._serial, version=version, boot=boot, wrong=wrong)), \
            Token("epoch", self._seq)
        for wanted, stream, subject in ((record, "RECORD_host", f"{HOST_LINE}.{HOST_NODE_RECORD}"),
                                        (key, state_stream(HOST_LINE), state_prefix(HOST_LINE) + HOST_NODE_KEY)):
            if wanted:
                link_commits(self._db, self._serial, Pipe.FLEET, stream, Batch((Read(token, subject, {}, value),), token, False),
                             self._judges)


    def silent(self) -> None:
        """Its bus started anew and it states nothing of itself, as on a release from before it could."""
        link_reached(self._db, self._serial, Pipe.FLEET, {state_stream(HOST_LINE): "older"})


class RecordingReboot:
    """A PiReboot that records each ask and answers `outcome` (None: not delivered)."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, NodeReboot]] = []
        self.outcome: NodeRebootOutcome | None = NodeRebootOutcome.ACCEPTED

    async def reboot(self, device_id: str, ask: NodeReboot) -> NodeRebootOutcome | None:
        self.asked.append((device_id, ask))
        return self.outcome


def reboot_queue(db: Database) -> None:
    """The job queue's tables, which the reboot route defers into."""
    apply_procrastinate_schema(db.dsn)


def publisher(db: Database, clock: Clock) -> ProcrastinatePublisher:
    """Central's publisher onto the queue."""
    return ProcrastinatePublisher(db.dsn, transactions=PgTransactions(db), outcomes=JobOutcomes(),
                                  assets=PgAssetRecords(clock), clock=clock, feed=None)


def install_reboot(db: Database, clock: Clock, device_id: str, *, boot: str, version: str) -> None:
    """An Install's reboot as Central queues it (central/infra/player_versions.py), of the start the Node
    states (`boot` "": it states none)."""
    with db.transaction() as conn:
        assert queue_reboot_in(conn, publisher(db, clock), device_id, request_id=str(uuid4()),
                               reason=f"install:{version}", by="central", boot=boot, version=version) == "queued"


def ask_reboot(db: Database, clock: Clock, device_id: str, command_id: UUID, *,
               reason: str = "console/2026-11-18/other-tab", by: Actor = "console") -> dict:
    """An operator's reboot as the route asks it (another page's, say): its answer."""
    reboot_queue(db)
    return OperatorReboots(db, publisher(db, clock)).request_operator_reboot(
        device_id, OperatorReboot(command_id, reason), by=by)


def run_queued(db: Database, device_id: str, *, delivered: bool = True,
               pi: RecordingReboot | None = None) -> RebootPi:
    """The worker runs the Node's one queued reboot with the real handler (the Node accepts it, or
    `delivered` is false; `pi` answers as it was told to), then the job is finished as the worker
    finishes it."""
    if pi is None:
        pi = RecordingReboot()
        pi.outcome = NodeRebootOutcome.ACCEPTED if delivered else None
    with db.transaction() as conn:
        [(job, status)] = pending_in(conn, RebootPi(request_id="x", device_id=device_id, reason="x", by="central", boot="",
                                                      version=""))
    assert status == "todo"
    off_thread(RebootPiHandler(pi, PgTransactions(db)).handle, job)
    with db.transaction() as conn:
        conn.execute("UPDATE procrastinate_jobs SET status='succeeded' WHERE status='todo' AND args->>'request_id'=%s",
                     (job.request_id,))
    return job
