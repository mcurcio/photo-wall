"""Reboot (decision 0038, step 3), through Central's real routes: the route fences the device, reads the boot
the Node states now, queues `RebootPi` with it and the console's command id and writes its ask in that
transaction; the worker's real `RebootPiHandler` asks the Node once (a recording `PiReboot` here) and records
the outcome; the progress read folds the ask with the Node's own statements as Central's real link store
writes them: asked -> accepted -> online again. No Player, port or Frame is part of it. The rule itself is
tests/test_pi_reboot_progress.py's, an Install's reboot tests/test_player_versions.py's.

Mutation probes: drop the route's pending-copy check -> a second command id while one is queued
answers 200 and queues nothing, fails; serve a reboot of the device read by another rule than the
route's -> the two reads differ, fails.
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from support.pi_reboots import (
    BOOT,
    NEXT_BOOT,
    RecordingReboot,
    StatingNode,
    reboot_queue,
    run_queued,
)
from test_node_boot import enroll
from test_registry import ADMIN

from central.app import create_app
from central.fleet.node_bus_presence import record_presence_in
from central.fleet.pi_reboot import (
    NODE_REBOOT_SECONDS,
    REBOOT_KINDS,
    queue_reboot_in,
    reboots_under_way_in,
)
from central.infra.events import link_action_in
from central.kernel.job_types import RebootPi
from contracts.layers import NodeRebootOutcome
from contracts.node_link import Pipe
from contracts.node_state import NodeReboot

HEADERS = {"Authorization": "Bearer " + ADMIN}
SERIAL = "c0ffee01"


@pytest.fixture
def pi(registry):
    """(client, device id, the worker's run of the one queued reboot, the recording Node, what it states)."""
    reboot_queue(registry.db)
    device = enroll(registry.db, SERIAL, registry.clock.utc())
    recording = RecordingReboot()
    node = StatingNode(registry.db, registry.clock, SERIAL, device)
    node.states()

    def run(outcome: NodeRebootOutcome | None = NodeRebootOutcome.ACCEPTED) -> RebootPi:
        recording.outcome = outcome
        return run_queued(registry.db, device, pi=recording)

    app = create_app(registry.db, registry.clock, ADMIN)
    with TestClient(app) as client:
        yield client, device, run, recording, node


def _reboot(client, device, command_id, reason="console/2026-11-18"):
    return client.post(f"/v1/operator/node/devices/{device}/reboots", headers=HEADERS,
                       json={"command_id": str(command_id), "reason": reason})


def _newest(client, device) -> dict | None:
    """The Node's newest reboot, which the progress route and the device read serve alike."""
    route, read = (client.get(f"/v1/operator/node/devices/{device}{path}", headers=HEADERS) for path in ("/reboots", ""))
    assert (route.status_code, read.status_code) == (200, 200), (route.text, read.text)
    assert read.json()["reboot"] == route.json()["reboot"]
    return route.json()["reboot"]


def _steps(reboot: dict) -> list[str]:
    """The steps reached."""
    return [step["step"] for step in reboot["steps"] if step["at"] is not None]


def test_an_operator_reboot_is_queued_then_asked_over_the_bus_and_shown(registry, pi):
    client, device, run_queued, pi_reboot, _ = pi
    first = uuid4()
    answer = _reboot(client, device, first)
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"duplicate": False}
    queued = _newest(client, device)
    assert (queued["request_id"], queued["reason"], queued["by"], queued["state"], _steps(queued)) == (
        str(first), "console/2026-11-18", "api-token", "in_progress", ["asked"])
    # The same command id again is a duplicate; another while it is queued is refused, and leaves no ask.
    assert _reboot(client, device, first).json() == {"duplicate": True}
    refused = _reboot(client, device, uuid4())
    assert refused.status_code == 409 and refused.json()["error"] == "node_reboot_outstanding"
    assert _newest(client, device)["request_id"] == str(first)
    job = run_queued()
    assert (job.request_id, job.by, job.boot, job.version) == (str(first), "api-token", BOOT, "")
    assert pi_reboot.asked == [(device, NodeReboot(request_id=str(first), boot=BOOT, reason="console/2026-11-18"))]
    asked = _newest(client, device)
    assert _steps(asked) == ["asked", "accepted"] and asked["steps"][1]["at"] >= asked["steps"][0]["at"]
    # Once run, a new request is queued; a Node that cannot begin one, and one with no link, each say so.
    for outcome, failure in ((NodeRebootOutcome.REBOOT_NOT_POSSIBLE, "reboot_not_possible"), (None, "not_delivered")):
        command = uuid4()
        assert _reboot(client, device, command, "console/2026-11-18/stuck").json() == {"duplicate": False}
        run_queued(outcome)
        newest = _newest(client, device)
        assert (newest["request_id"], newest["reason"], newest["state"], newest["failure"]) == (
            str(command), "console/2026-11-18/stuck", "failed", failure)


def test_a_reboot_ends_at_the_nodes_next_boot_whatever_else_it_says(registry, pi):
    """Acceptance 6: no Player ever states anything here. Mutation probe: end it on any statement of the
    Node -> the old boot's new fault reads online again; read another layer's records -> the later start
    moves when it was online again."""
    client, device, run_queued, _, node = pi
    assert _newest(client, device) is None
    command = uuid4()
    _reboot(client, device, command)
    asked = _newest(client, device)
    assert (asked["request_id"], asked["by"], asked["reason"], asked["version"], asked["state"], asked["failure"]) == (
        str(command), "api-token", "console/2026-11-18", None, "in_progress", None)
    assert _steps(asked) == ["asked"]
    run_queued()
    node.states(wrong=())                                    # still the boot it was asked of
    accepted = _newest(client, device)
    assert (accepted["state"], _steps(accepted)) == ("in_progress", ["asked", "accepted"])
    with registry.db.transaction() as conn:
        assert reboots_under_way_in(conn) == {device}
    node.states(NEXT_BOOT)
    done = _newest(client, device)
    assert (done["state"], done["failure"], _steps(done)) == ("done", None, ["asked", "accepted", "online_again"])
    with registry.db.transaction() as conn:
        assert reboots_under_way_in(conn) == frozenset()
    node.states(str(uuid4()))                                # a later start of it changes nothing
    assert _newest(client, device) == done


def test_a_boot_whose_record_was_lost_ends_it_by_the_key(registry, pi):
    client, device, run_queued, _, node = pi
    _reboot(client, device, uuid4())
    run_queued()
    node.states(NEXT_BOOT, record=False)
    assert _newest(client, device)["state"] == "done"


def test_a_node_central_does_not_hear_has_no_boot_to_name_but_a_command_id_asked_already_is_a_duplicate(registry, pi):
    """Acceptance 8. Mutation probe: judge the 409 first -> a retried request is refused."""
    client, device, _, _, _ = pi
    first = uuid4()
    _reboot(client, device, first)
    with registry.db.transaction() as conn:
        record_presence_in(conn, {device: False}, 2.0)
    assert _reboot(client, device, first).json() == {"duplicate": True}
    refused = _reboot(client, device, uuid4())
    assert (refused.status_code, refused.json()["error"]) == (409, "node_not_heard")
    assert _newest(client, device)["request_id"] == str(first)


def _age(registry, device, seconds: float) -> None:
    with registry.db.transaction() as conn:
        conn.execute("UPDATE events SET recorded_at = recorded_at - %s WHERE device_id = %s AND kind = 'link-action'",
                     (seconds, device))


def test_a_request_the_worker_reaches_too_late_is_not_carried_out(registry, pi):
    """Mutation probe: drop the handler's age check -> a Node reboots hours after anyone asked."""
    client, device, run_queued, pi_reboot, _ = pi
    _reboot(client, device, uuid4())
    _age(registry, device, NODE_REBOOT_SECONDS + 1)
    assert _newest(client, device)["state"] == "late"
    run_queued()
    assert pi_reboot.asked == []
    newest = _newest(client, device)
    assert (newest["state"], newest["failure"]) == ("failed", "not_delivered")


def test_a_reboot_the_central_before_this_one_recorded_is_not_judged(registry, pi):
    """Its rows name no boot and no answer, so whether the Node came back cannot be told: on the deploy a
    Node that had restarted read "The Node did not answer". Mutation probe: drop the filter in
    `newest_reboot_in` -> it reads failed, not delivered."""
    client, device, run_queued, _, _ = pi
    old = {"request_id": str(uuid4()), "reason": "install:v2.0.0", "by": "central"}
    with registry.db.transaction() as conn:
        link_action_in(conn, device, Pipe.FLEET, REBOOT_KINDS.asked, old)
        link_action_in(conn, device, Pipe.FLEET, REBOOT_KINDS.outcome, {**old, "delivered": True})
    assert _newest(client, device) is None
    with registry.db.transaction() as conn:
        assert reboots_under_way_in(conn) == frozenset()
    command = uuid4()                                        # one asked since is shown
    _reboot(client, device, command)
    run_queued()
    assert (_newest(client, device)["request_id"], _newest(client, device)["state"]) == (str(command), "in_progress")


def test_an_install_reboot_is_shown_and_an_ask_off_the_queue_holds_nothing_back(registry, pi):
    client, device, run_queued, _, _ = pi
    publisher, install = client.app.state.content.publisher, str(uuid4())
    with registry.db.transaction() as conn:   # as Install queues it
        assert queue_reboot_in(conn, publisher, device, request_id=install, reason="install:v2.0.0", by="central",
                               boot=BOOT, version="v2.0.0") == "queued"
        assert queue_reboot_in(conn, publisher, device, request_id=install, reason="install:v2.0.0", by="central",
                               boot=BOOT, version="v2.0.0") == "duplicate"
        assert queue_reboot_in(conn, publisher, device, request_id=str(uuid4()), reason="install:v2.0.0", by="central",
                               boot=BOOT, version="v2.0.0") == "outstanding"
    # Install's queued reboot holds the Node's one pending copy: the operator's is refused.
    assert _reboot(client, device, uuid4()).status_code == 409
    run_queued()
    shown = _newest(client, device)
    assert (shown["request_id"], shown["reason"], shown["by"], shown["version"], _steps(shown)) == (
        install, "install:v2.0.0", "central", "v2.0.0", ["asked", "accepted"])
    # An ask whose job left the queue without an outcome holds no later one back.
    lost = uuid4()
    assert _reboot(client, device, lost).status_code == 200
    with registry.db.transaction() as conn:
        conn.execute("DELETE FROM procrastinate_jobs WHERE status='todo'")
    newest = _newest(client, device)
    assert (newest["request_id"], _steps(newest)) == (str(lost), ["asked"])
    assert _reboot(client, device, uuid4()).json() == {"duplicate": False}


def test_a_reboot_needs_an_active_device_and_the_new_body(registry, pi):
    client, device, _, _, _ = pi
    unknown = "device-" + "ef" * 32
    for answer in (_reboot(client, unknown, uuid4()),
                   client.get(f"/v1/operator/node/devices/{unknown}/reboots", headers=HEADERS)):
        assert answer.status_code == 403 and answer.json()["error"] == "node_device_unavailable"
    old = client.post(f"/v1/operator/node/devices/{device}/reboots", headers=HEADERS, json={
        "command_id": str(uuid4()), "session_id": str(uuid4()), "device_generation": 1,
        "operator_audit_ref": "console/2026-11-18", "valid_for_seconds": 30})
    assert old.status_code == 422 and old.json()["error"] == "invalid_operator_reboot"
    assert _reboot(client, device, uuid4(), reason="two words").status_code == 422
    assert _reboot(client, device, uuid4(), reason="r" * 129).status_code == 422       # the contract's bound
    assert client.post(f"/v1/operator/node/devices/{device}/reboots",
                       json={"command_id": str(uuid4()), "reason": "x"}).status_code in (401, 403)
    assert client.get(f"/v1/operator/node/devices/{device}/reboots").status_code in (401, 403)
    assert _newest(client, device) is None
    assert _reboot(client, device, uuid4(), reason="r" * 128).status_code == 200
