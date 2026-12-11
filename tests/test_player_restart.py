"""Restart Player (decision 0038), through Central's real routes: the route fences the device, reads the
boot and run the Player states now, queues `RestartPlayer` with them and the console's request id and
writes its ask in that transaction; the worker's real `RestartPlayerHandler` asks the Node once (a
recording `PlayerRestarter` here) and records the outcome; the progress read folds the ask with the
Player's own statements as Central's real link store writes them: asked -> stopped -> starting up ->
running, each with its time. No Frame and no picture is part of it.

The broker's side (one stop, one start, never repeated) is tests/node/apps/test_app_restart.py's; the
whole path over a real bus is tests/integration/test_central_player_layer.py's.

Mutation probes: ignore `boot` in the fold -> a rebooted Node's Running reads done, fails; let `late`
end the ask -> a later Running does not finish it, fails; take Running of the old run as done -> the
statement of the press ends it, fails; drop the handler's age check -> a Node is asked hours later, fails.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from support.pi_reboots import reboot_queue
from test_node_boot import enroll as enroll_device
from test_node_fleet_hosts import on_line, reached
from test_registry import ADMIN, enroll

from central.app import create_app
from central.db import ProcessTransactionClock
from central.fleet.link_asks import Ask
from central.fleet.node_bus_presence import record_hub_reachable_in, record_presence_in
from central.fleet.player_restart import (
    PLAYER_RESTART_SECONDS,
    PLAYER_RESTARTS_PATH,
    PlayerRestartView,
    RestartFailure,
    RestartPlayerHandler,
    RestartStateName,
    Stated,
    restart_progress,
)
from central.infra.job_queue import pending_in
from central.infra.node_link_store import PgLinkStores
from central.infra.transactions import PgTransactions
from central.kernel.job_types import CATALOG, RebootPi, RestartPlayer
from contracts.layers import PlayerRestartOutcome, PlayerRestartStep, PlayerWord
from contracts.node_link import Pipe
from contracts.node_player import (
    APPS_LINE,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    LastRestart,
    PlayerRestart,
    PlayerState,
    encode_player_state,
)
from contracts.node_state import HOST_NODE_KEY, NodeState, encode_node_state
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read

HEADERS = {"Authorization": "Bearer " + ADMIN}
SERIAL = "c0ffee02"
BOOT, NEXT_BOOT = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
OLD, NEW, NEWER = f"{BOOT}.3", f"{BOOT}.4", f"{BOOT}.5"


def said(word: PlayerWord, run: str | None, restart: LastRestart | None = None, *, boot: str = BOOT) -> PlayerState:
    return PlayerState(state=word, boot=boot, run=run, version="1.2.3", notes=(), last_restart=restart)


def step(request_id: object, which: PlayerRestartStep, new_run: str | None = None) -> LastRestart:
    return LastRestart(request_id=str(request_id), step=which, new_run=new_run)


class RecordingRestarter:
    """A PlayerRestarter that records each ask and answers `outcome` (None: not delivered)."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, PlayerRestart]] = []
        self.outcome: PlayerRestartOutcome | None = PlayerRestartOutcome.ACCEPTED

    async def restart(self, device_id: str, ask: PlayerRestart) -> PlayerRestartOutcome | None:
        self.asked.append((device_id, ask))
        return self.outcome


class Node:
    """One enrolled Node with a Player and no Frame, online to Central, its Player running; the
    worker's run of the queued restart with the real handler, and what the Player states, committed by
    the real link store."""

    def __init__(self, registry, client: TestClient) -> None:
        self.registry, self.client = registry, client
        self.device = enroll_device(registry.db, SERIAL, registry.clock.utc())
        enroll(registry, device_id=self.device)
        self.broker = RecordingRestarter()
        self.path = PLAYER_RESTARTS_PATH.format(device_id=self.device)
        self._seq = 0
        with registry.db.transaction() as conn:
            record_presence_in(conn, {self.device: True}, 1.0)
            record_hub_reachable_in(conn, True, times=ProcessTransactionClock(registry.clock))
            conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
        reached(registry, SERIAL, APPS_LINE)
        self.states(said(PlayerWord.RUNNING, OLD))

    def ask(self, request_id, device: str | None = None):
        path = self.path if device is None else PLAYER_RESTARTS_PATH.format(device_id=device)
        return self.client.post(path, headers=HEADERS, json={"request_id": str(request_id)})

    def progress(self) -> PlayerRestartView | None:
        read = self.client.get(self.path, headers=HEADERS)
        assert read.status_code == 200, read.text
        restart = read.json()["restart"]
        return None if restart is None else PlayerRestartView.model_validate(restart)

    def run_queued(self, outcome: PlayerRestartOutcome | None = PlayerRestartOutcome.ACCEPTED) -> RestartPlayer:
        """The worker runs the Node's one queued restart with the real handler, then finishes it."""
        self.broker.outcome = outcome
        db = self.registry.db
        with db.transaction() as conn:
            [(job, status)] = pending_in(conn, self.probe())
        assert status == "todo"
        with ThreadPoolExecutor(1) as worker:   # on its own thread, as the worker's loop is
            worker.submit(asyncio.run, RestartPlayerHandler(self.broker, PgTransactions(db)).handle(job)).result(30)
        with db.transaction() as conn:
            conn.execute("UPDATE procrastinate_jobs SET status='succeeded' WHERE status='todo' "
                         "AND args->>'request_id'=%s", (job.request_id,))
        return job

    def probe(self) -> RestartPlayer:
        return RestartPlayer(request_id="x", device_id=self.device, by="central", boot=BOOT, run="")

    def states(self, player: PlayerState, *, record: bool = True) -> None:
        """The Player's statement as its line carries it: a record of the change, and the key."""
        self._seq += 1
        value = encode_player_state(player)
        if record:
            read = Read(Token("epoch", self._seq), f"{APPS_LINE}.{PLAYER_STATE_RECORD}", {}, value)
            asyncio.run(PgLinkStores(self.registry.db).store(SERIAL, Pipe.FLEET).commit(
                "RECORD_apps", Batch((read,), read.token, False)))
        on_line(self.registry, SERIAL, PLAYER_STATE_KEY, value, self._seq, line=APPS_LINE)


@pytest.fixture
def node(registry):
    reboot_queue(registry.db)
    with TestClient(create_app(registry.db, registry.clock, ADMIN)) as client:
        yield Node(registry, client)


def _steps(view: PlayerRestartView) -> dict[str, float | None]:
    return {step.step.value: step.at for step in view.steps}


def test_restart_player_is_a_job_of_its_own_queued_once_per_node():
    assert RestartPlayer in CATALOG and RestartPlayer.queued_by == ("device_id",) == RebootPi.queued_by
    assert RestartPlayer.delivery.retry == ()               # a person's request is never repeated
    assert RestartPlayer.job_name != RebootPi.job_name


def test_a_restart_names_the_run_it_was_asked_of_and_is_read_step_by_step(node):
    """asked -> stopped -> starting up -> running, each with its time, in order; no Frame is fed."""
    assert node.progress() is None
    request = uuid4()
    answer = node.ask(request)
    assert answer.status_code == 200 and answer.json() == {"duplicate": False}, answer.text
    view = node.progress()
    assert (view.request_id, view.by, view.state, view.failure) == (
        str(request), "api-token", RestartStateName.IN_PROGRESS, None)
    assert list(_steps(view)) == ["asked", "stopped", "starting_up", "running"]
    asked = _steps(view)["asked"]
    assert asked is not None and list(_steps(view).values())[1:] == [None, None, None]
    # A double tap is one request; another while it is queued is refused and leaves no ask.
    assert node.ask(request).json() == {"duplicate": True}
    refused = node.ask(uuid4())
    assert refused.status_code == 409 and refused.json()["error"] == "node_player_restart_outstanding"
    node.run_queued()
    assert node.broker.asked == [(node.device, PlayerRestart(request_id=str(request), boot=BOOT, run=OLD))]
    assert _steps(node.progress()) == {"asked": asked, "stopped": None, "starting_up": None, "running": None}

    node.states(said(PlayerWord.STARTING_UP, None, step(request, PlayerRestartStep.STOPPED)))
    stopped = _steps(node.progress())
    assert stopped["stopped"] >= asked and stopped["starting_up"] is None
    started = step(request, PlayerRestartStep.STARTED, NEW)
    node.states(said(PlayerWord.STARTING_UP, NEW, started))
    view = node.progress()
    assert view.state is RestartStateName.IN_PROGRESS and _steps(view)["running"] is None
    assert _steps(view)["stopped"] == stopped["stopped"] <= _steps(view)["starting_up"]
    node.states(said(PlayerWord.RUNNING, NEW, started))
    done = node.progress()
    assert (done.state, done.failure) == (RestartStateName.DONE, None)
    times = list(_steps(done).values())
    assert all(at is not None for at in times) and times == sorted(times)
    assert len(node.broker.asked) == 1                      # reading never asks again
    # Once run, a new request is a new restart, of the run that runs now, and the read is the newest's.
    again = uuid4()
    assert node.ask(again).json() == {"duplicate": False}
    newest = node.progress()
    assert (newest.request_id, newest.state) == (str(again), RestartStateName.IN_PROGRESS)
    assert _steps(newest)["stopped"] is None
    assert node.run_queued().run == NEW


def test_a_stopped_player_is_started(node):
    node.states(said(PlayerWord.STOPPED, None))
    request = uuid4()
    assert node.ask(request).status_code == 200
    node.run_queued()
    assert node.broker.asked[0][1].run is None
    assert node.progress().state is RestartStateName.IN_PROGRESS     # the Stopped it was asked of ends nothing
    node.states(said(PlayerWord.RUNNING, NEW, step(request, PlayerRestartStep.STARTED, NEW)))
    assert node.progress().state is RestartStateName.DONE


def test_a_statement_whose_record_was_lost_is_read_from_the_lines_key(node):
    request = uuid4()
    node.ask(request)
    node.run_queued()
    node.states(said(PlayerWord.RUNNING, NEW, step(request, PlayerRestartStep.STARTED, NEW)), record=False)
    view = node.progress()
    assert view.state is RestartStateName.DONE
    assert len({_steps(view)[each] for each in ("stopped", "starting_up", "running")}) == 1


@pytest.mark.parametrize(("outcome", "failure"), [
    (None, RestartFailure.NOT_DELIVERED),
    (PlayerRestartOutcome.ANOTHER_IN_PROGRESS, RestartFailure.ANOTHER_IN_PROGRESS),
    (PlayerRestartOutcome.PLAYER_NOT_PREPARED, RestartFailure.PLAYER_NOT_PREPARED),
])
def test_a_restart_the_node_did_not_take_says_why_and_is_not_asked_again(node, outcome, failure):
    node.ask(uuid4())
    node.run_queued(outcome)
    view = node.progress()
    assert (view.state, view.failure) == (RestartStateName.FAILED, failure)
    assert len(node.broker.asked) == 1
    with node.registry.db.transaction() as conn:              # nothing is queued behind it
        assert pending_in(conn, node.probe()) == ()


def test_a_request_the_worker_reaches_too_late_is_not_carried_out(node):
    """The worker was stopped or its queue stalled: past PLAYER_RESTART_SECONDS nobody watches, so the
    Node is not asked hours later; the job ends and a new request can be made."""
    request = uuid4()
    node.ask(request)
    with node.registry.db.transaction() as conn:
        conn.execute("UPDATE events SET recorded_at = recorded_at - %s WHERE kind='link-action' "
                     "AND body->'body'->>'request_id' = %s", (PLAYER_RESTART_SECONDS + 1, str(request)))
    assert node.progress().state is RestartStateName.LATE
    assert node.ask(uuid4()).status_code == 409               # still queued: no second copy
    node.run_queued()
    assert node.broker.asked == []
    view = node.progress()
    assert (view.state, view.failure) == (RestartStateName.FAILED, RestartFailure.NOT_DELIVERED)
    again = uuid4()
    assert node.ask(again).status_code == 200
    node.run_queued()
    assert [ask.request_id for _, ask in node.broker.asked] == [str(again)]


def test_a_player_not_heard_of_cannot_be_asked(node):
    """Offline, or nothing stated: there is no boot or run to name, so nothing is queued. A request id
    already asked is still the same request."""
    request = uuid4()
    assert node.ask(request).status_code == 200
    with node.registry.db.transaction() as conn:
        record_presence_in(conn, {node.device: False}, 2.0)
    assert node.ask(request).json() == {"duplicate": True}
    refused = node.ask(uuid4())
    assert refused.status_code == 409 and refused.json()["error"] == "node_player_not_heard"
    with node.registry.db.transaction() as conn:
        record_presence_in(conn, {node.device: True}, 3.0)
    reached(node.registry, SERIAL, APPS_LINE, epoch="another")    # online again, and nothing stated yet
    assert node.ask(uuid4()).json()["error"] == "node_player_not_heard"
    assert node.run_queued().request_id == str(request)           # the one job there is


def test_a_restart_needs_an_active_device_a_request_id_and_the_operator(node):
    unknown = "device-" + "ef" * 32
    refused = node.ask(uuid4(), device=unknown)
    assert refused.status_code == 403 and refused.json()["error"] == "node_device_unavailable"
    assert node.client.get(PLAYER_RESTARTS_PATH.format(device_id=unknown), headers=HEADERS).status_code == 403
    for body in ({}, {"request_id": "not-a-uuid"}, {"request_id": str(uuid4()), "reason": "x"},
                 {"command_id": str(uuid4())}):
        bad = node.client.post(node.path, headers=HEADERS, json=body)
        assert bad.status_code == 422 and bad.json()["error"] == "invalid_operator_player_restart", bad.text
    assert node.client.post(node.path, json={"request_id": str(uuid4())}).status_code in (401, 403)
    assert node.client.get(node.path).status_code in (401, 403)
    assert node.progress() is None and node.broker.asked == []


def test_a_nodes_reboot_and_its_players_restart_are_queued_apart(node):
    """One pending copy per Node and per kind: a queued reboot does not hold Restart Player back."""
    on_line(node.registry, SERIAL, HOST_NODE_KEY, encode_node_state(NodeState(serial=SERIAL, version="v1", boot=BOOT)), 1)
    queued = node.client.post(f"/v1/operator/node/devices/{node.device}/reboots", headers=HEADERS,
                              json={"command_id": str(uuid4()), "reason": "console/2026-11-22"})
    assert queued.status_code == 200, queued.text
    assert node.ask(uuid4()).json() == {"duplicate": False}
    device = node.client.get(f"/v1/operator/node/devices/{node.device}", headers=HEADERS).json()
    assert len(device["reboot_commands"]) == 1                # the restart is no reboot record


# -- the fold, on its own clock --------------------------------------------------------------------

ASKED = {"request_id": "r1", "by": "person:matt", "boot": BOOT, "run": OLD}
STOPPED, STARTED = step("r1", PlayerRestartStep.STOPPED), step("r1", PlayerRestartStep.STARTED, NEW)
OTHERS = step("r2", PlayerRestartStep.STARTED, NEWER)
DELIVERED, ALREADY = PlayerRestartOutcome.ACCEPTED, PlayerRestartOutcome.ALREADY_DONE


def _fold(*players: PlayerState, outcome: PlayerRestartOutcome | None | str = DELIVERED, now: float = 1030.0,
          run: str | None = OLD) -> PlayerRestartView:
    """The ask at 1000, its answer at 1001 ("queued": not run yet), each statement a second apart from 1002."""
    body = {**ASKED, "run": run}
    answered = None if outcome == "queued" else {
        **body, "delivered": outcome is not None, "outcome": None if outcome is None else outcome.value}
    ask = Ask("r1", body if answered is None else answered, 1000.0, answered,
              None if answered is None else 1001.0, outstanding=answered is None)
    return restart_progress(ask, [Stated(1002.0 + index, player) for index, player in enumerate(players)], now=now)


def _read(view: PlayerRestartView) -> tuple[str, str | None, list[float | None]]:
    return view.state.value, None if view.failure is None else view.failure.value, [each.at for each in view.steps]


W = PlayerWord


@pytest.mark.parametrize(("players", "outcome", "read"), [
    # 1. The Node did not take it.
    ((), None, ("failed", "not_delivered", [1000, None, None, None])),
    ((), PlayerRestartOutcome.ANOTHER_IN_PROGRESS, ("failed", "another_in_progress", [1000, None, None, None])),
    ((), PlayerRestartOutcome.PLAYER_NOT_PREPARED, ("failed", "player_not_prepared", [1000, None, None, None])),
    # 2. Another boot: whatever that boot's Player says, this ask's run is gone.
    ((said(W.RUNNING, f"{NEXT_BOOT}.1", boot=NEXT_BOOT),), DELIVERED,
     ("failed", "node_rebooted", [1000, None, None, None])),
    ((said(W.RUNNING, f"{NEXT_BOOT}.1", boot=NEXT_BOOT),), ALREADY,
     ("failed", "node_rebooted", [1000, None, None, None])),
    ((said(W.STARTING_UP, None, STOPPED), said(W.STARTING_UP, None, boot=NEXT_BOOT)), DELIVERED,
     ("failed", "node_rebooted", [1000, 1002, None, None])),
    # 3. The restart this ask names, step by step.
    ((said(W.RUNNING, OLD, step("r1", PlayerRestartStep.COULD_NOT_STOP)),), DELIVERED,
     ("failed", "could_not_stop", [1000, None, None, None])),
    ((said(W.STOPPED, None, step("r1", PlayerRestartStep.COULD_NOT_START)),), DELIVERED,
     ("failed", "could_not_start", [1000, 1002, None, None])),
    ((said(W.STARTING_UP, None, STOPPED),), DELIVERED, ("in_progress", None, [1000, 1002, None, None])),
    ((said(W.STARTING_UP, None, STOPPED), said(W.STARTING_UP, NEW, STARTED)), DELIVERED,
     ("in_progress", None, [1000, 1002, 1003, None])),
    ((said(W.STARTING_UP, None, STOPPED), said(W.STARTING_UP, NEW, STARTED), said(W.RUNNING, NEW, STARTED)),
     DELIVERED, ("done", None, [1000, 1002, 1003, 1004])),
    ((said(W.STARTING_UP, NEW, STARTED), said(W.NOT_RESPONDING, NEW, STARTED)), DELIVERED,
     ("failed", "new_run_not_responding", [1000, 1002, 1002, None])),
    ((said(W.STARTING_UP, NEW, STARTED), said(W.STOPPED, None, STARTED)), DELIVERED,
     ("failed", "new_run_stopped", [1000, 1002, 1002, None])),
    # What a run does after it was Running is no longer this ask's; nor is a reboot days later.
    ((said(W.RUNNING, NEW, STARTED), said(W.STOPPED, None, STARTED)), DELIVERED,
     ("done", None, [1000, 1002, 1002, 1002])),
    ((said(W.RUNNING, NEW, STARTED), said(W.STARTING_UP, None, boot=NEXT_BOOT)), DELIVERED,
     ("done", None, [1000, 1002, 1002, 1002])),
    # 4. The run it names is no longer the current one: the current one is judged.
    ((said(W.RUNNING, NEWER, OTHERS),), ALREADY, ("done", None, [1000, 1002, 1002, 1002])),
    ((said(W.NOT_RESPONDING, NEWER, OTHERS),), ALREADY,
     ("failed", "new_run_not_responding", [1000, None, None, None])),
    ((said(W.STOPPED, None),), ALREADY, ("failed", "new_run_stopped", [1000, None, None, None])),
    ((said(W.STARTING_UP, NEWER, OTHERS),), ALREADY, ("in_progress", None, [1000, None, None, None])),
    # The run the person asked to end is never taken for the one that follows it.
    ((said(W.RUNNING, OLD),), DELIVERED, ("in_progress", None, [1000, None, None, None])),
    ((said(W.RUNNING, OLD),), "queued", ("in_progress", None, [1000, None, None, None])),
    ((said(W.NOT_RESPONDING, OLD),), DELIVERED, ("in_progress", None, [1000, None, None, None])),
    # 5. Can't tell ends nothing.
    ((said(W.CANT_TELL, NEW, STARTED),), DELIVERED, ("in_progress", None, [1000, 1002, 1002, None])),
    ((said(W.CANT_TELL, NEW, STARTED), said(W.RUNNING, NEW, STARTED)), DELIVERED,
     ("done", None, [1000, 1002, 1002, 1003])),
])
def test_the_fold(players, outcome, read):
    assert _read(_fold(*players, outcome=outcome)) == read


def test_a_stopped_player_s_ask_is_not_ended_by_the_stopped_it_was_asked_of():
    assert _read(_fold(said(W.STOPPED, None), run=None))[:2] == ("in_progress", None)
    assert _read(_fold(said(W.STOPPED, None), said(W.RUNNING, NEW, STARTED), run=None))[:2] == ("done", None)


def test_past_the_limit_it_reads_late_and_a_later_statement_still_ends_it():
    """Mutation probe: let `late` end the ask -> the Running that came after the limit is not read."""
    limit = 1000.0 + PLAYER_RESTART_SECONDS
    starting = said(W.STARTING_UP, NEW, STARTED)
    assert _fold(starting, now=limit).state is RestartStateName.IN_PROGRESS
    late = _fold(starting, now=limit + 0.5)
    assert _read(late) == ("late", None, [1000, 1002, 1002, None]) and late.by == "person:matt"
    assert _fold(outcome="queued", now=limit + 0.5).state is RestartStateName.LATE
    assert _fold(starting, said(W.RUNNING, NEW, STARTED), now=5000.0).state is RestartStateName.DONE
    assert _fold(starting, said(W.STOPPED, None, STARTED), now=5000.0).failure is RestartFailure.NEW_RUN_STOPPED
