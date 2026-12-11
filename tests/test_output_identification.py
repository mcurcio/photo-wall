"""Central persistence, eligibility and delivery for output identification."""

from fastapi.testclient import TestClient
from support.devices import node_of
from support.frames import frame_body
from support.output_report import report_modes
from support.player_state import player_state
from test_registry import ADMIN, enroll, hello

from central.app import create_app
from contracts.player_control import ControlHello


def negotiate(client, player):
    response = client.post("/v1/player/hello", headers={
        "Authorization": "Bearer " + player["token"],
    }, json={"authority_epoch": player["authority_epoch"], "schemas": [2],
             "capabilities": ["identify_output"]})
    assert response.status_code == 200
    assert response.json() == {"authority_epoch": player["authority_epoch"],
                               "schema": 2, "capabilities": ["identify_output"]}


def test_identify_output_is_delivered_over_the_socket_then_expires(registry):
    player, _, _ = enroll(registry)
    app = create_app(registry.db, registry.clock, ADMIN)
    operator = {"Authorization": "Bearer " + ADMIN}
    with TestClient(app) as client:
        negotiate(client, player)
        accepted = client.post(
            f"/v1/operator/node/devices/{node_of(registry, player['player_id'])}/outputs/HDMI-A-2/identify",
            headers=operator,
        )
        assert accepted.status_code == 200
        receipt = accepted.json()
        assert set(receipt) == {"request_id", "output_id", "expires_at"}
        assert receipt["output_id"] == "HDMI-A-2"
        assert receipt["expires_at"] == registry.clock.utc() + 15

        state = player_state(client, player["token"])
        assert state["identify_output"] == {
            "request_id": receipt["request_id"], "output_id": "HDMI-A-2",
            "authority_epoch": 1, "remaining_seconds": 15,
        }
        assert state["identify_expires_at"] == receipt["expires_at"]
        assert state["delivery_sequence"] == 1

        registry.clock.advance(6)
        later = player_state(client, player["token"])
        assert later["identify_output"]["remaining_seconds"] == 9
        assert later["identify_expires_at"] == receipt["expires_at"]
        assert later["delivery_id"] == state["delivery_id"]
        assert later["delivery_sequence"] == state["delivery_sequence"]
        registry.clock.advance(9)
        expired = player_state(client, player["token"])
        assert expired["identify_output"] is None
        assert expired["identify_expires_at"] is None
        assert expired["delivery_sequence"] == state["delivery_sequence"] + 1


def test_a_screen_that_appeared_after_the_player_started_is_offered_and_identified(registry):
    """Decision 0038, issue #156: Display Host's report is what a screen is judged by once there is
    one, not the enrollment's. Mutation probe: read the enrollment's alone -> Identify answers 409."""
    player, _, request = enroll(registry, report=False)
    with registry.db.transaction() as conn:        # no cable at the Player's start
        conn.execute("UPDATE outputs SET observation = observation || "
                     "'{\"connected\": false, \"width_px\": 0, \"height_px\": 0}'::jsonb")

    def screens():
        return {row.output_id: (row.observation.connected, row.observation.width_px, row.observation.height_px,
                                row.reported_at is not None) for row in registry.inventory().outputs}
    assert screens() == {"HDMI-A-1": (False, 0, 0, False), "HDMI-A-2": (False, 0, 0, False)}
    report_modes(registry, request.device_id, ("HDMI-A-2",), (2560, 1440))
    assert screens() == {"HDMI-A-1": (False, 0, 0, False), "HDMI-A-2": (True, 2560, 1440, True)}
    with TestClient(create_app(registry.db, registry.clock, ADMIN)) as client:
        negotiate(client, player)
        url = f"/v1/operator/node/devices/{node_of(registry, player['player_id'])}/outputs/HDMI-A-2/identify"
        operator = {"Authorization": "Bearer " + ADMIN}
        asked = client.post(url, headers=operator)
        assert asked.status_code == 200, asked.text
        assert player_state(client, player["token"])["identify_output"]["request_id"] == asked.json()["request_id"]
        report_modes(registry, request.device_id, ("HDMI-A-2",), None)     # pulled out again
        assert player_state(client, player["token"])["identify_output"] is None
        assert client.post(url, headers=operator).json() == {"error": "output_disconnected"}


def test_identify_output_supersedes_and_stops_when_bound_or_disconnected(registry):
    player, _, _ = enroll(registry, report=False)
    app = create_app(registry.db, registry.clock, ADMIN)
    operator = {"Authorization": "Bearer " + ADMIN}
    with TestClient(app) as client:
        negotiate(client, player)
        unauthorized = client.post(
            f"/v1/operator/node/devices/{node_of(registry, player['player_id'])}/outputs/HDMI-A-1/identify")
        assert unauthorized.status_code == 401
        unknown = client.post(
            f"/v1/operator/node/devices/{node_of(registry, player['player_id'])}/outputs/HDMI-A-9/identify",
            headers=operator,
        )
        assert unknown.status_code == 404

        url = f"/v1/operator/node/devices/{node_of(registry, player['player_id'])}/outputs"
        first = client.post(f"{url}/HDMI-A-1/identify", headers=operator).json()
        second = client.post(f"{url}/HDMI-A-2/identify", headers=operator).json()
        assert first["request_id"] != second["request_id"]
        assert player_state(client, player["token"])["identify_output"][
            "request_id"] == second["request_id"]

        with registry.db.transaction() as conn:
            conn.execute("UPDATE outputs SET observation=jsonb_set(observation,'{connected}', 'false') "
                         "WHERE device_id=(SELECT device_id FROM players WHERE id=%s) AND output_id='HDMI-A-2'", (player["player_id"],))
        assert player_state(client, player["token"])["identify_output"] is None
        disconnected = client.post(f"{url}/HDMI-A-2/identify", headers=operator)
        assert disconnected.status_code == 409
        assert disconnected.json() == {"error": "output_disconnected"}

        assert client.post("/v1/operator/frames", headers=operator, json=frame_body("portrait")).status_code == 201
        active = client.post(f"{url}/HDMI-A-1/identify", headers=operator)
        assert active.status_code == 200
        assert client.put("/v1/operator/frames/portrait/binding", headers=operator, json={
            "device_id": node_of(registry, player["player_id"]), "output_id": "HDMI-A-1", "expected_generation": 0,
        }).status_code == 200
        assert player_state(client, player["token"])["identify_output"] is None
        bound = client.post(f"{url}/HDMI-A-1/identify", headers=operator)
        assert bound.status_code == 409 and bound.json() == {"error": "output_bound"}


def test_identify_output_epoch_is_fenced_by_reenrollment(registry):
    player, key, request = enroll(registry)
    registry.control_hello(player["player_id"], ControlHello(
        authority_epoch=player["authority_epoch"], schemas=(2,),
        capabilities=("identify_output",)))
    registry.identify_output(node_of(registry, player["player_id"]), "HDMI-A-2", by="console")
    current, _, _ = enroll(registry, key=key, device_id=request.device_id)
    hello(registry, current, ("identify_output",))
    app = create_app(registry.db, registry.clock, ADMIN)
    with TestClient(app) as client:
        state = player_state(client, current["token"])
        assert state["identify_output"] is None

        retired = client.post(
            f"/v1/operator/node/devices/{node_of(registry, player['player_id'])}/retire",
            headers={"Authorization": "Bearer " + ADMIN},
        )
        assert retired.status_code == 200
        assert client.post(
            f"/v1/operator/node/devices/{node_of(registry, player['player_id'])}/outputs/HDMI-A-2/identify",
            headers={"Authorization": "Bearer " + ADMIN},
        ).json() == {"error": "unknown_or_retired_node"}
