"""A Frame's queue at Central (decision 0067): the console asks, Central asks the Node's own Content, and the answer
is said by Central's photo ids. The Node is the real Content, reached in the bytes that cross the bus.

Mutation probes: answer the Node's `about` or `show` -> an Immich id reaches the console, fails; take any asset id
-> a photo of another library is added, fails; send the operator's name -> it is on the Node, fails."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from support.asked_node import AskedNode, given
from support.home_immich import ref
from support.photo_pools import FIXTURE_CONNECTION, photo, seed_pool
from test_registry import ADMIN, enroll
from test_registry import frame as a_frame

from central.app import create_app
from central.db import ProcessTransactionClock
from central.infra.own_show_store import PgOwnShows
from central.node_queues.ports import QueueFrame
from central.own_shows.model import OwnShowChoice

HEADERS = {"Authorization": "Bearer " + ADMIN}
QUEUE = "/v1/operator/frames/portrait/queue"


@pytest.fixture
def node(tmp_path):
    return AskedNode(tmp_path)


@pytest.fixture
def console(registry, node):
    """A Node with a Frame and a Photo source; `family` holds photos 1 to 3 of its library and one video."""
    _, _, request = enroll(registry)
    a_frame(registry)
    registry.bind("portrait", request.device_id, "HDMI-A-1", expected_generation=0, by="console")
    seed_pool(registry, "family:1", [
        *(photo(f"p{number}", taken_at=number).model_copy(update={"upstream_id": ref(number)}) for number in (1, 2, 3)),
        photo("v", taken_at=9, kind="video")])
    PgOwnShows(registry.db, times=ProcessTransactionClock(registry.clock)).keep(
        request.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    node.device_id, node.pi.clock.wall = request.device_id, registry.clock.utc()
    with TestClient(create_app(registry.db, registry.clock, ADMIN, node_calls=node), headers=HEADERS) as client:
        yield client


def assets(registry) -> dict[str, str]:
    """Central's id of each photo of the source, by the library's."""
    with registry.db.transaction() as conn:
        return {row["upstream"]: row["asset_id"] for row in conn.execute(
            "SELECT upstream_id::text AS upstream,asset_id FROM photo_pool_rows").fetchall()}


def edits(console, *changes, request="r1", queue="everyday.portrait", **more):
    return console.post(QUEUE + "/edits", json={"request": request, "queue": queue, "changes": list(changes), **more})


def test_the_console_adds_moves_and_takes_out_by_centrals_ids_alone(console, node, registry):
    known = assets(registry)
    said = edits(console, {"do": "add", "asset_ids": [known[ref(1)], known[ref(2)]], "stays": 20})
    assert said.status_code == 200, said.text
    first, second = said.json()["items"]
    assert (first["photo"]["asset_id"], first["stays"], first["added"]) == (known[ref(1)], 20, "program")     # the token is no person
    said = edits(console, {"do": "move", "items": [second["id"]], "to": {"at": "first"}},
                 {"do": "stay", "item": first["id"], "stays": None, "crop": None}, request="r2").json()
    assert [(item["id"], item["stays"]) for item in said["items"]] == [(second["id"], 20), (first["id"], None)]
    read = console.get(QUEUE)
    assert read.json()["state"] == "answered" and read.json()["queues"] == [said]
    assert edits(console, {"do": "remove", "items": [first["id"]]}, request="r3").json()["items"] == [said["items"][0]]
    assert ref(1) not in read.text and ref(2) not in read.text
    assert {(asked[0], asked[1]) for asked in node.asked} == {(node.device_id, "content")}


def test_a_photo_of_no_source_has_no_picture_and_a_signed_in_person_is_named(console, node, registry, monkeypatch):
    from central.infra.node_queue_store import PgQueueFacts
    from contracts.node_queue import Add, Asker, NewItem
    by = "person:op_" + "a" * 16
    node.pi.edit(Add(items=(NewItem(show=ref(8)),)), queue="everyday.portrait", by=Asker(kind="person", name=by))
    monkeypatch.setattr(PgQueueFacts, "names", lambda self, actors: dict.fromkeys(actors, "Anna"))
    [item] = console.get(QUEUE).json()["queues"][0]["items"]
    assert (item["photo"], item["added"], item["added_by"]) == (None, "person", "Anna")


@pytest.mark.parametrize("who, kind", [("console", "person"), ("person:op_" + "a" * 16, "person"),
                                       ("client:op_" + "a" * 16, "program"), ("api-token", "program")])
def test_who_asks_is_centrals_word_for_them_and_a_person_only_if_one_pressed(who, kind):
    from central.node_queues.service import _asker
    assert (_asker(who).kind, _asker(who).name) == (kind, who)


def test_what_cannot_be_done_is_refused_by_name_and_says_no_library_id(console, node, registry):
    known = assets(registry)
    refused = [
        edits(console, {"do": "clear"}, {"do": "add", "asset_ids": ["asset-of-no-source"]}),
        edits(console, {"do": "add", "asset_ids": [next(asset for upstream, asset in known.items()
                                                       if upstream not in {ref(1), ref(2), ref(3)})]}),      # the video
        edits(console, {"do": "remove", "items": ["gone"]}),
        edits(console, {"do": "clear"}, queue="everyday.other"),
        edits(console, {"do": "clear"}, queue="everyday.other.portrait"),
        edits(console, {"do": "clear"}, queue="now.x.portrait"),
        console.post(QUEUE + "/skip", json={"request": "s"}),
        console.get("/v1/operator/frames/nowhere/queue")]
    assert [(answer.status_code, answer.json()) for answer in refused] == [
        (422, {"error": "unknown-photo", "change": 1}), (422, {"error": "unknown-photo", "change": 0}),
        (409, {"error": "item-gone", "change": 0}), (409, {"error": "unknown-queue"}), (409, {"error": "unknown-queue"}),
        (409, {"error": "unknown-queue"}), (409, {"error": "nothing-on-screen"}), (404, {"error": "unknown-frame"})]
    node.pi.content.take(given(never=(ref(1),)))
    answer = edits(console, {"do": "add", "asset_ids": [known[ref(1)]]}, request="again")
    assert answer.json() == {"error": "never-show", "change": 0}


def test_another_source_is_shown_for_a_while_and_taken_off(console, node, registry):
    shown = console.post(QUEUE + "/show-now", json={"request": "t", "source_ref": "family:1", "seconds": 30, "lasts": 600})
    assert shown.status_code == 204, shown.text
    everyday, now = console.get(QUEUE).json()["queues"]
    assert (everyday["kind"], now["kind"], now["seconds"], now["until"]) == ("everyday", "show-now", 30, registry.clock.utc() + 600)
    assert console.post(QUEUE + "/back-to-normal", json={"request": "b"}).status_code == 204
    assert len(console.get(QUEUE).json()["queues"]) == 1
    unknown = console.post(QUEUE + "/show-now", json={"request": "u", "source_ref": "none:1", "seconds": 30})
    assert (unknown.status_code, unknown.json()) == (422, {"error": "unknown-source"})


def test_a_node_out_of_reach_or_with_no_source_says_so(console, node, registry, monkeypatch):
    node.away = True
    assert console.get(QUEUE).json() == {"frame_id": "portrait", "library": FIXTURE_CONNECTION, "state": "not-reached", "queues": []}
    assert edits(console, {"do": "clear"}).status_code == 503
    with registry.db.transaction() as conn:
        conn.execute("DELETE FROM own_shows")
    asked = len(node.asked)
    assert console.get(QUEUE).json()["state"] == "none"
    assert edits(console, {"do": "clear"}).json() == {"error": "no-queue"} and len(node.asked) == asked


def test_a_source_of_another_library_is_not_the_nodes_to_show(console, monkeypatch):
    from central.infra.node_queue_store import PgQueueFacts
    monkeypatch.setattr(PgQueueFacts, "frame", lambda self, frame_id: QueueFrame("d", "another"))
    answer = console.post(QUEUE + "/show-now", json={"request": "u", "source_ref": "family:1", "seconds": 30})
    assert answer.json() == {"error": "other-library"} and FIXTURE_CONNECTION != "another"


def test_nobody_signed_out_reads_or_edits(console):
    for method, path in (("get", ""), ("post", "/edits"), ("post", "/skip"), ("post", "/show-now"), ("post", "/back-to-normal")):
        assert console.request(method, QUEUE + path, headers={"Authorization": "Bearer wrong"}, json=None if method == "get" else {}).status_code == 401
