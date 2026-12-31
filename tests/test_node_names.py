"""What a Node is called (decision 0061, central/fleet/node_names.py), on real PostgreSQL: the name a person
gave, else its Frames', else its serial's.

Mutation probes: name by the Frames before the given name -> the first test fails; drop the unique index's
`lower` or its `retired_at` -> the name tests fail; write `changed_at` with a name -> the install timing fails."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_frame_names import ADMIN, AUTH
from test_node_fleet_hosts import _device, hardware, seed_device
from test_registry import enroll, frame

from central.app import create_app
from central.fleet.node_names import node_called, node_names_in
from central.fleet.problem_words import node_words
from central.registry import RegistryError

A, B = "device-" + "a" * 64, "device-" + "b" * 64


@pytest.mark.parametrize(("given", "frames", "called"), [
    ("Mantel Pi", ("Fireplace",), "Mantel Pi"),
    (None, ("Fireplace",), "Fireplace Node"),
    (None, ("Hall", "Stairs"), "Hall and Stairs Node"),
    (None, (), "Node 28d0c1"),
])
def test_a_node_is_called_by_its_name_then_its_frames_then_its_serial(given, frames, called):
    assert node_called(given, frames, serial="1000000028d0c1", device_id="device-1") == called


def test_a_node_with_no_serial_is_named_by_its_device_id():
    assert node_called(None, (), serial=None, device_id="demo") == "Node demo"


def names(registry):
    with registry.db.transaction() as conn:
        return node_names_in(conn)


def test_a_given_name_replaces_the_frames_everywhere_and_taking_it_back_brings_theirs(registry):
    with registry.db.transaction() as conn:
        seed_device(conn, A, "1000000028d0c1")
    enroll(registry, count=1, device_id=A)
    frame(registry)
    bound = registry.inventory().outputs[0]
    registry.bind("portrait", A, bound.output_id, expected_generation=0, by="console")
    by_frame = names(registry)[A]
    assert by_frame.endswith(" Node") and _device(hardware(registry).fleet_hosts(), A)["given_name"] is None
    assert registry.name_node(A, "Mantel Pi", by="person:matt") == {"device_id": A, "name": "Mantel Pi"}
    served = _device(hardware(registry).fleet_hosts(), A)
    assert (served["name"], served["given_name"]) == ("Mantel Pi", "Mantel Pi")
    assert [player.node_name for player in registry.inventory().players] == ["Mantel Pi"]
    assert registry.name_node(A, None, by="person:matt")["name"] == by_frame


def test_two_nodes_in_use_never_share_a_name_and_a_retired_one_frees_its_own(registry):
    enroll(registry, count=1, device_id=A)
    enroll(registry, count=1, device_id=B)
    registry.name_node(A, "Hall", by="person:matt")
    with pytest.raises(RegistryError, match="name_taken"):
        registry.name_node(B, "hALL", by="person:matt")
    registry.name_node(A, "HALL", by="person:matt")  # its own, in other letters
    registry.retire(A, by="person:matt")
    assert registry.name_node(B, "Hall", by="person:matt")["name"] == "Hall"
    for device in (A, "device-unknown"):  # retired, and never known
        with pytest.raises(RegistryError, match="unknown_node"):
            registry.name_node(device, "Other", by="person:matt")


def test_naming_a_node_leaves_the_time_its_install_is_told_by(registry):
    enroll(registry, count=1, device_id=A)
    read = "SELECT changed_at, changed_by, named_at, named_by FROM devices WHERE device_id=%s"
    with registry.db.transaction() as conn:
        before = conn.execute(read, (A,)).fetchone()
    registry.name_node(A, "Hall", by="person:matt")
    with registry.db.transaction() as conn:
        after = conn.execute(read, (A,)).fetchone()
    assert (after["changed_at"], after["changed_by"]) == (before["changed_at"], before["changed_by"])
    assert before["named_by"] is None and after["named_at"] is not None and after["named_by"] == "person:matt"


def test_a_problem_says_only_the_frames_the_name_leaves_out():
    def title(name, *frames):
        return node_words(name, "node", "too_hot", frames)[0]
    assert title("Hall Node", "Hall") == "Hall Node is too hot"
    assert title("Mantel Pi", "Hall", "Stairs") == "Mantel Pi (Hall, Stairs) is too hot"
    assert title("Hallway Pi", "Hall") == "Hallway Pi (Hall) is too hot"


def test_the_route_answers_what_the_node_is_called_and_its_refusals(registry):
    enroll(registry, count=1, device_id=A)
    enroll(registry, count=1, device_id=B)
    with TestClient(create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)) as client:
        def put(name, device=A, headers=AUTH):
            answer = client.put(f"/v1/operator/node/devices/{device}/name", headers=headers, json={"name": name})
            return answer.status_code, answer.json()
        assert put("Mantel Pi") == (200, {"device_id": A, "name": "Mantel Pi"})
        assert put("mantel pi", B) == (409, {"error": "name_taken"})
        assert put("Other", "device-unknown") == (404, {"error": "unknown_node"})
        assert put("")[0] == put("x" * 61)[0] == 422 and put("Y", headers={})[0] == 401
        assert put(None)[1]["name"].startswith("Node ")
