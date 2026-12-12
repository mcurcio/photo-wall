"""Show now's routes on the real app over PostgreSQL (central/show_now_routes.py; decision 0036,
As built: slice 3): Show now on chosen Frames with an end, Back to normal, the ends the flow offers
and the everyday defaults (settings #84 and #86)."""
from __future__ import annotations

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from support.house_time import LONDON, at, set_house
from test_display_identity import _frame
from test_operator_frames import ADMIN, AUTH
from test_operator_scope import _guarded

from central.app import create_app
from central.infra.show_now_store import EVERYDAY_DEFAULTS
from central.runtime import Contribution, Scene

FRAMES = ("hall", "kitchen", "den")
NIGHT_OFF = "/v1/operator/power/night-off"


def _garden() -> Scene:
    return Scene(scene_id="garden", loop=True, cycle_seconds=600, contributions=tuple(
        Contribution(target=f"frame:{frame}", source_refs=("library:1",)) for frame in FRAMES))


def _app(registry):
    set_house(registry.db, LONDON)
    for frame in FRAMES:
        _frame(registry, frame)
    registry.clock.advance(at(LONDON, "2026-10-12T12:00") - registry.clock.utc())
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    app.state.coordinator.runtime.command("set_scene", _garden(), by="console")
    return app


def _show(client, activation_id, frame_ids, end, **more):
    return client.post("/v1/operator/activations", headers=AUTH, json={
        "scene_id": "garden", "activation_id": activation_id, "frame_ids": list(frame_ids), "end": end, **more})


def _night_off_on(client, frame_ids):
    stored = client.get(NIGHT_OFF, headers=AUTH).json()
    saved = client.put(NIGHT_OFF, headers=AUTH, json={
        "expected_revision": stored["night_off"]["revision"], "night_off": {
            "off": {"at": "clock", "time": "23:00"}, "on": {"at": "clock", "time": "07:00"},
            "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            "frames": {"kind": "frames", "frame_ids": sorted(frame_ids)}, "darkness": "display-off"}})
    assert saved.status_code == 200, saved.text


def test_show_now_and_back_to_normal_ask_operate(registry):
    """Show now and Back to normal are everyday actions: their routes ask for `operate`, not
    `admin`, while cancel stays `admin`'s; and through them a Show now plays on the chosen Frames
    until its end, started by the caller, and Back to normal finishes it.
    Mutation probe: leave `admin` on activate -> the activation route is not an everyday one."""
    app = _app(registry)
    auth = app.state.operator_auth
    routes = {(method, route.path): route for route in app.routes if isinstance(route, APIRoute)
              for method in route.methods}
    for key in (("POST", "/v1/operator/activations"), ("POST", "/v1/operator/runs/{run_id}/finish")):
        assert _guarded(routes[key].dependant, auth.operate), key
        assert not _guarded(routes[key].dependant, auth.admin), key
    assert _guarded(routes[("POST", "/v1/operator/runs/{run_id}/cancel")].dependant, auth.admin)

    with TestClient(app) as client:
        started = _show(client, "garden-now", ("hall", "kitchen"), {"kind": "after", "seconds": 3600})
        assert started.status_code == 200, started.text
        admission = started.json()
        assert admission["status"] == "admitted"
        runs = client.get("/v1/operator/runtime", headers=AUTH).json()["current"]["runs"]
        run = next(run for run in runs if run["run_id"] == admission["run_id"])
        assert sorted(run["participants"]) == ["frame:hall", "frame:kitchen"]
        assert run["ends_at"] == registry.clock.utc() + 3600
        assert run["started_by"] == "api-token"
        assert _show(client, "garden-now", ("hall", "kitchen"),
                     {"kind": "after", "seconds": 3600}).json() == admission   # a double tap is one

        finished = client.post(f"/v1/operator/runs/{admission['run_id']}/finish", headers=AUTH)
        assert finished.status_code == 200, finished.text
        run = next(run for run in finished.json()["runs"] if run["run_id"] == admission["run_id"])
        assert run["finish_requested_at"] == registry.clock.utc()


def test_show_now_refusals_name_their_code(registry):
    app = _app(registry)
    with TestClient(app) as client:
        until_night_off = {"kind": "night-off"}
        cases = [
            (client.post("/v1/operator/activations", headers=AUTH, json={
                "scene_id": "ghost", "activation_id": "a1", "frame_ids": ["hall"],
                "end": {"kind": "until-stopped"}}), 404, "unknown_scene"),
            (_show(client, "a2", ("hall", "attic"), {"kind": "until-stopped"}), 422, "frames_not_in_scene"),
            (_show(client, "a3", ("hall",), until_night_off), 409, "no_night_off"),
            (_show(client, "a4", ("hall",), {"kind": "after"}), 422, "invalid_show_now"),
            (client.post("/v1/operator/activations", headers=AUTH, content=b"[]"), 422, "invalid_show_now"),
        ]
        for response, status, code in cases:
            assert (response.status_code, response.json()) == (status, {"error": code})
        assert client.get("/v1/operator/runtime", headers=AUTH).json()["current"]["runs"] == []


def test_until_night_off_ends_at_the_chosen_frames_earliest(registry):
    """The flow's offer and the Run's end are one value: the chosen Frames' next Night off."""
    app = _app(registry)
    with TestClient(app) as client:
        ends = client.get("/v1/operator/show-now/ends", headers=AUTH, params={"frame_id": ["hall", "den"]})
        assert ends.json() == {"now": registry.clock.utc(), "night_off": None}
        _night_off_on(client, ("den",))
        ends = client.get("/v1/operator/show-now/ends", headers=AUTH, params={"frame_id": ["hall", "den"]})
        tonight = at(LONDON, "2026-10-12T23:00")
        assert ends.json() == {"now": registry.clock.utc(), "night_off": tonight}
        started = _show(client, "tonight", ("hall", "den"), {"kind": "night-off"})
        assert started.json()["status"] == "admitted", started.text
        runs = client.get("/v1/operator/runtime", headers=AUTH).json()["current"]["runs"]
        assert next(run for run in runs if run["run_id"] == started.json()["run_id"])["ends_at"] == tonight


def test_everyday_defaults_round_trip(registry):
    """Settings #84 and #86 read their defaults until saved, then what was saved, from the one
    `singletons` document with its audit fields.
    Mutation probe: write to a second singleton name -> the read still answers the defaults."""
    app = _app(registry)
    with TestClient(app) as client:
        assert client.get("/v1/operator/everyday-defaults", headers=AUTH).json() == {
            "show_now_seconds": 3600, "pause_seconds": 3600}
        saved = client.put("/v1/operator/everyday-defaults", headers=AUTH,
                           json={"show_now_seconds": 7200, "pause_seconds": 1800})
        assert saved.status_code == 200, saved.text
        assert client.get("/v1/operator/everyday-defaults", headers=AUTH).json() == {
            "show_now_seconds": 7200, "pause_seconds": 1800}
        refused = client.put("/v1/operator/everyday-defaults", headers=AUTH,
                             json={"show_now_seconds": 10, "pause_seconds": 1800})
        assert refused.status_code == 422
    with registry.db.transaction() as conn:
        stored = EVERYDAY_DEFAULTS.read_in(conn)
    assert (stored.value.show_now_seconds, stored.changed_by, stored.revision) == (7200, "api-token", 1)
