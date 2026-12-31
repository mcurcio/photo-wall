"""Control negotiation, the one state envelope and epoch-scoped control evidence."""

import json
import re
import threading
import typing
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect
from support.devices import node_of
from support.player_state import player_state
from support.position import LIGHTING, PORTRAIT_ON_WIDE, save_position
from test_registry import ADMIN, enroll, frame

from central.app import create_app
from central.coordination import Coordinator
from central.player_control_protocol import project_state, state_digest
from central.registry import RegistryError
from contracts.models import (
    Commit,
    Continuation,
    Layer,
    Model,
    OutputBinding,
    Plan,
    PlayerConfiguration,
    Revocation,
    SparePhoto,
    UnfilledSpan,
    Variant,
)
from contracts.photo_crop import CENTRED
from contracts.player_control import (
    CAPABILITIES,
    RESTING_SHOWS,
    SCENE_PACE,
    SPARE_PHOTOS,
    ControlAck,
    ControlHello,
    ControlSelection,
    select_control,
)
from player.service import PlayerService


class _WireValue:
    def __init__(self, value):
        self.value = value

    def model_dump(self, *, mode):
        assert mode == "json"
        return self.value


def test_a_delivery_is_named_by_its_state_alone():
    """Its own id and sequence are no part of what it says."""
    base = {"configuration": {}, "plan": None, "commits": [], "revocations": []}
    assert state_digest(base) == state_digest({**base, "delivery_id": "1" * 32, "delivery_sequence": 4})
    assert state_digest(base) != state_digest({**base, "commits": [{}]})


def test_future_control_schema_offer_selects_highest_known_common():
    offer = ControlHello(authority_epoch=3, schemas=(1, 3, 2),
                         capabilities=("future_capability",))
    assert select_control(offer) == ControlSelection(
        authority_epoch=3, schema=2, capabilities=())
    for schemas in ((3,), (1,)):
        assert select_control(ControlHello(authority_epoch=3, schemas=schemas,
                                           capabilities=())) is None
    with pytest.raises(ValidationError):
        ControlSelection(authority_epoch=3, schema=1)
    with pytest.raises(ValidationError):
        ControlHello(authority_epoch=3, schemas=(0, 2), capabilities=())
    with pytest.raises(ValidationError):
        ControlHello(authority_epoch=3, schemas=(2, 2), capabilities=())


def test_state_before_hello_is_refused(registry):
    """No state reaches a session that has not negotiated: the WebSocket closes. Mutation probe:
    serve an unnegotiated epoch any envelope."""
    player, _, _ = enroll(registry)
    app = create_app(registry.db, registry.clock, ADMIN)
    headers = {"Authorization": "Bearer " + player["token"]}
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect("/v1/player/session", headers=headers) as socket:
                socket.receive_json()
        assert closed.value.code == 1008
    with pytest.raises(RegistryError, match="control_negotiation_required"):
        registry.issue_control_delivery_record(player["player_id"], player["authority_epoch"], "0" * 64)


def test_hello_without_a_control_row_negotiates_the_current_epoch(registry):
    """A missing control session (enrollment opens one; nothing else removes it) is an open epoch."""
    player, _, _ = enroll(registry)
    with registry.db.transaction() as conn:
        conn.execute("UPDATE players SET control_session=NULL WHERE id=%s",
                     (player["player_id"],))
    app = create_app(registry.db, registry.clock, ADMIN)
    headers = {"Authorization": "Bearer " + player["token"]}
    offer = {"authority_epoch": player["authority_epoch"], "schemas": [2],
             "capabilities": ["future_capability"]}
    with TestClient(app) as client:
        hello = client.post("/v1/player/hello", json=offer, headers=headers)
        assert hello.status_code == 200
        assert hello.json() == {"authority_epoch": player["authority_epoch"],
                                "schema": 2, "capabilities": []}
        assert player_state(client, player["token"])["delivery_sequence"] == 1
        refused = client.post("/v1/player/hello", json={**offer, "schemas": [1]},
                              headers=headers)
        assert refused.status_code == 409


def test_central_clock_on_the_state_never_makes_a_new_delivery(registry):
    """Every state answer carries Central's clock (the Player's show-clock sample, decision 0032),
    read outside the delivery digest: two reads of an unchanged state are one delivery although
    their clocks differ. Mutation probe: add `server_time` inside `finalize` -> a second record."""
    player, _, _ = enroll(registry)
    app = create_app(registry.db, registry.clock, ADMIN)
    headers = {"Authorization": "Bearer " + player["token"]}
    offer = {"authority_epoch": player["authority_epoch"], "schemas": [2],
             "capabilities": ["future_capability"]}
    with TestClient(app) as client:
        assert client.post("/v1/player/hello", json=offer, headers=headers).status_code == 200
        first = player_state(client, player["token"])
        registry.clock.advance(7)
        second = player_state(client, player["token"])
    assert first["server_time"] == pytest.approx(second["server_time"] - 7)
    assert (second["delivery_id"], second["delivery_sequence"]) == (
        first["delivery_id"], first["delivery_sequence"])


def test_a_refused_state_leaves_hello_open_and_new_epoch_can_negotiate(registry):
    player, key, request = enroll(registry)
    app = create_app(registry.db, registry.clock, ADMIN)
    offer = {"authority_epoch": player["authority_epoch"], "schemas": [2],
             "capabilities": ["future_capability"]}
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            player_state(client, player["token"])
        late = client.post("/v1/player/hello", json=offer, headers={
            "Authorization": "Bearer " + player["token"]})
        assert late.status_code == 200
        newer, _, _ = enroll(registry, key=key, device_id=request.device_id)
        headers = {"Authorization": "Bearer " + newer["token"]}
        offer["authority_epoch"] = newer["authority_epoch"]
        hello = client.post("/v1/player/hello", json=offer, headers=headers)
        assert hello.status_code == 200
        assert hello.json() == {"authority_epoch": newer["authority_epoch"],
                                "schema": 2, "capabilities": []}
        assert client.post("/v1/player/hello", json=offer, headers=headers).json() == hello.json()
        conflict = client.post("/v1/player/hello", json={**offer, "capabilities": []},
                               headers=headers)
        assert conflict.status_code == 409
        assert conflict.json() == {"error": "control_negotiation_conflict"}


def test_v2_applied_ack_replays_exact_receipt_until_superseded_and_epoch_fenced(registry):
    from player.service import State

    player, key, request = enroll(registry)
    app = create_app(registry.db, registry.clock, ADMIN)
    headers = {"Authorization": "Bearer " + player["token"]}
    offer = {"authority_epoch": player["authority_epoch"], "schemas": [2],
             "capabilities": ["future_capability"]}
    with TestClient(app) as client:
        assert client.post("/v1/player/hello", json=offer, headers=headers).status_code == 200
        state = player_state(client, player["token"])
        assert set(state) == {"configuration", "plan", "commits", "revocations",
                              "delivery_id", "delivery_sequence", "server_time"}
        assert state["delivery_sequence"] == 1
        State.model_validate(state)
        report = {"authority_epoch": player["authority_epoch"],
                  "delivery_id": state["delivery_id"], "result": "applied"}
        accepted = client.post(
            "/v1/player/control-acks", json=report, headers=headers).json()
        assert accepted["accepted"] is True
        assert accepted["receipt"] == {
            "schema": 1, "authority_epoch": player["authority_epoch"],
            "delivery_id": state["delivery_id"], "delivery_sequence": 1,
            "state_digest": accepted["receipt"]["state_digest"],
            "ack_nonce": accepted["receipt"]["ack_nonce"],
        }
        assert re.fullmatch(r"[0-9a-f]{64}", accepted["receipt"]["state_digest"])
        assert re.fullmatch(r"[0-9a-f]{64}", accepted["receipt"]["ack_nonce"])
        assert "ack_nonce" not in registry.control_fact(player["player_id"])
        with registry.db.transaction() as conn:
            first = conn.execute(
                "SELECT (control_session->>'applied_at')::float8 AS applied_at, "
                "(control_session->>'applied_sequence')::bigint AS applied_sequence FROM players WHERE id=%s",
                (player["player_id"],),
            ).fetchone()
        assert first["applied_at"] is not None and first["applied_sequence"] == 1
        registry.clock.advance(10)
        assert client.post("/v1/player/control-acks", json=report,
                           headers=headers).json() == accepted
        with registry.db.transaction() as conn:
            repeated = conn.execute(
                "SELECT (control_session->>'applied_at')::float8 AS applied_at, "
                "(control_session->>'applied_sequence')::bigint AS applied_sequence FROM players WHERE id=%s",
                (player["player_id"],),
            ).fetchone()
        assert repeated == first
        # Unchanged state is the same delivery again, so its receipt stays current; only
        # Central's clock, read as it answers, moved.
        again = player_state(client, player["token"])
        assert again == {**state, "server_time": state["server_time"] + 10}
        assert client.post("/v1/player/control-acks", json=report,
                           headers=headers).json() == accepted
        # A real change is a new delivery, and the old receipt is no longer current.
        frame(registry, "changed")
        registry.bind("changed", node_of(registry, player["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
        assert player_state(client, player["token"])["delivery_id"] != state[
            "delivery_id"]
        assert client.post("/v1/player/control-acks", json=report, headers=headers).json() == {
            "accepted": False}
        newer, _, _ = enroll(registry, key=key, device_id=request.device_id)
        stale = client.post("/v1/player/control-acks", json=report, headers={
            "Authorization": "Bearer " + newer["token"]})
        assert stale.status_code == 403


def test_delivery_sequence_and_applied_receipt_remain_distinct_from_latest_result(registry):
    player, _, _ = enroll(registry)
    player_id, epoch = player["player_id"], player["authority_epoch"]
    registry.control_hello(player_id, ControlHello(
        authority_epoch=epoch, schemas=(2,), capabilities=()))
    first = registry.issue_control_delivery_record(player_id, epoch, "a" * 64)
    assert registry.issue_control_delivery_record(player_id, epoch, "a" * 64) == first
    assert first["delivery_sequence"] == 1
    first_ack = ControlAck(authority_epoch=epoch, delivery_id=first["delivery_id"],
                           result="applied")
    receipt = registry.control_ack_response(player_id, first_ack)
    assert receipt.accepted and receipt.receipt is not None
    assert registry.control_ack_response(player_id, first_ack) == receipt
    second = registry.issue_control_delivery_record(player_id, epoch, "b" * 64)
    assert second["delivery_sequence"] == 2
    assert registry.control_ack_response(player_id, first_ack).model_dump(exclude_none=True) == {
        "accepted": False}
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT control_session->>'applied_ack_nonce' AS applied_ack_nonce FROM players "
                            "WHERE id=%s", (player_id,)).fetchone()[
                                "applied_ack_nonce"] is None
    assert not registry.control_ack_response(player_id, ControlAck(
        authority_epoch=epoch, delivery_id=first["delivery_id"], result="applied")).accepted
    rejected = registry.control_ack_response(player_id, ControlAck(
        authority_epoch=epoch, delivery_id=second["delivery_id"], result="rejected"))
    assert rejected.model_dump(exclude_none=True) == {"accepted": True}
    assert registry.control_ack_response(player_id, first_ack).model_dump(
        exclude_none=True) == {"accepted": False}
    fact = registry.control_fact(player_id)
    assert fact["issued_sequence"] == 2
    assert fact["applied_sequence"] == 1
    assert fact["applied_delivery_id"] == first["delivery_id"]
    assert fact["applied_digest"] == "a" * 64
    assert fact["last_delivery_id"] == second["delivery_id"]
    assert fact["last_result_sequence"] == 2
    assert fact["last_result_digest"] == "b" * 64
    assert fact["last_result"] == "rejected"


@pytest.mark.parametrize("newer", ["pending", "rejected"])
def test_a_state_changed_back_after_a_newer_delivery_is_a_new_delivery(registry, newer):
    """Only the applied delivery that is still the latest is re-sent. Once a newer one was
    issued, a return to the applied state is a newer sequence, never the old one the Player
    would drop as superseded. Mutation probe: reuse on `applied_delivery_id` alone."""
    player, _, _ = enroll(registry)
    player_id, epoch = player["player_id"], player["authority_epoch"]
    registry.control_hello(player_id, ControlHello(
        authority_epoch=epoch, schemas=(2,), capabilities=()))
    first = registry.issue_control_delivery_record(player_id, epoch, "a" * 64)
    assert registry.control_ack_response(player_id, ControlAck(
        authority_epoch=epoch, delivery_id=first["delivery_id"], result="applied")).accepted
    assert registry.issue_control_delivery_record(player_id, epoch, "a" * 64) == first
    second = registry.issue_control_delivery_record(player_id, epoch, "b" * 64)
    if newer == "rejected":
        assert registry.control_ack_response(player_id, ControlAck(
            authority_epoch=epoch, delivery_id=second["delivery_id"], result="rejected")).accepted
    back = registry.issue_control_delivery_record(player_id, epoch, "a" * 64)
    assert back["delivery_sequence"] == 3 and back["delivery_id"] != first["delivery_id"]


@pytest.mark.parametrize("result", ["rejected", "parsed_execution_unavailable"])
def test_a_resent_delivery_that_does_not_take_is_recorded_and_reissued(registry, result):
    """The Player re-applies a re-sent delivery; if that fails, the failure is the latest
    result, the old receipt stops being current and the next poll is a fresh delivery.
    Mutation probe: drop the negative-result branch for the applied delivery."""
    player, _, _ = enroll(registry)
    player_id, epoch = player["player_id"], player["authority_epoch"]
    registry.control_hello(player_id, ControlHello(
        authority_epoch=epoch, schemas=(2,), capabilities=()))
    first = registry.issue_control_delivery_record(player_id, epoch, "a" * 64)
    applied = ControlAck(authority_epoch=epoch, delivery_id=first["delivery_id"],
                         result="applied")
    assert registry.control_ack_response(player_id, applied).receipt is not None
    assert registry.issue_control_delivery_record(player_id, epoch, "a" * 64) == first
    failed = registry.control_ack_response(player_id, ControlAck(
        authority_epoch=epoch, delivery_id=first["delivery_id"], result=result))
    assert failed.model_dump(exclude_none=True) == {"accepted": True}
    assert registry.control_fact(player_id)["last_result"] == result
    assert not registry.control_ack_response(player_id, applied).accepted
    fresh = registry.issue_control_delivery_record(player_id, epoch, "a" * 64)
    assert fresh["delivery_sequence"] == 2 and fresh["delivery_id"] != first["delivery_id"]


@pytest.mark.parametrize("operation", ["ack", "reissue"])
def test_control_expiry_is_sampled_after_waiting_for_player_lock(
        registry, monkeypatch, operation):
    player, _, _ = enroll(registry)
    player_id, epoch = player["player_id"], player["authority_epoch"]
    registry.control_hello(player_id, ControlHello(
        authority_epoch=epoch, schemas=(2,), capabilities=()))
    first = registry.issue_control_delivery_record(player_id, epoch, "a" * 64)
    waiting = threading.Event()
    original = registry._control_player

    def mark_lock_wait(conn, locked_player_id, locked_epoch, *, lock=True):
        if lock:            # a read takes no row lock, so never waits (2026-11-16)
            waiting.set()
        original(conn, locked_player_id, locked_epoch, lock=lock)

    monkeypatch.setattr(registry, "_control_player", mark_lock_wait)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with registry.db.transaction() as conn:
            conn.execute("SELECT id FROM players WHERE id=%s FOR UPDATE", (player_id,))
            if operation == "ack":
                ack = ControlAck(authority_epoch=epoch,
                                 delivery_id=first["delivery_id"], result="applied")
                future = executor.submit(registry.control_ack_response, player_id, ack)
                assert waiting.wait(timeout=2)
                registry.clock.advance(61)
            else:
                # The same state, read unlocked, is the same delivery while it is pending; once
                # expired the reissue writes, so it waits for the row lock first.
                registry.clock.advance(61)
                future = executor.submit(registry.issue_control_delivery_record,
                                         player_id, epoch, "a" * 64)
                assert waiting.wait(timeout=2)
        outcome = future.result(timeout=5)
    if operation == "ack":
        assert outcome.model_dump(exclude_none=True) == {"accepted": False}
    else:
        assert outcome["delivery_id"] != first["delivery_id"]
        assert outcome["delivery_sequence"] == first["delivery_sequence"] + 1


def after_end_plan() -> tuple[PlayerConfiguration, Plan]:
    """A kept photo, then a black ending that keeps nothing, then a plain overlay."""
    binding = OutputBinding(output_id="HDMI-A-1", frame_id="frame-0", generation=1,
                            lighting=LIGHTING, display_mm=None)
    configuration = PlayerConfiguration(player_id="p-" + "a" * 32, authority_epoch=1,
                                        configuration_revision=1, bindings=(binding,),
                                        enabled_outputs=("HDMI-A-1",))
    common = dict(run_id="run-1", output_id="HDMI-A-1", frame_id="frame-0", binding_generation=1)
    photo = Variant(asset_id="asset-b", recipe_id="e" * 64, sha256="b" * 64, size=10, media_type="image/jpeg", width=10, height=10)
    layers = (
        Layer(assignment_id="kept", start=0, end=10, media_origin=0, variant=photo,
              crop=CENTRED, after_end="keep_this_photo", **common),
        Layer(assignment_id="ending", start=10, end=14, media_origin=10, presentation="black",
              after_end="keep_nothing", **common),
        Layer(assignment_id="overlay", start=14, end=20, media_origin=14, variant=photo,
              crop=CENTRED, priority=5, **common),
    )
    return configuration, Plan(plan_id="plan-1", revision=1, player_id=configuration.player_id,
                               authority_epoch=1, issued_at=0, valid_from=0, valid_until=20,
                               bindings=(binding,), layers=layers)


def test_every_session_is_sent_the_after_state_and_this_player_reads_it():
    """A plan layer's `after_end` reaches every negotiated session as sent; there is no
    down-converted yes/no flag. Mutation probe: drop `after_end` from the projection."""
    configuration, plan = after_end_plan()
    state = project_state({"configuration": configuration, "plan": plan, "commits": (), "revocations": ()}, ())
    layers = state["plan"]["layers"]
    assert [layer["after_end"] for layer in layers] == [
        "keep_this_photo", "keep_nothing", "leave_as_is"]
    assert not any("retain_on_expiry" in layer for layer in layers)
    sent = {**state, "delivery_id": "1" * 32, "delivery_sequence": 1,  # as finalize adds them
            "server_time": 0.0}                                         # as timed_state adds it
    assert PlayerService._state(sent).plan == plan


class _UnfilledSpanBeforeOnItsWay(Model):
    """An unfilled span as a Player released before `on_its_way` reads it (closed to unknown fields,
    as every Model): a newer Central meets it while its Pi keeps its release until Install."""
    output_id: str
    start: float
    end: float


class _PlanBeforeOnItsWay(Plan):
    unfilled: tuple[_UnfilledSpanBeforeOnItsWay, ...] = ()


def test_an_older_player_reads_every_plan_this_central_sends_it():
    """A span a photo is on its way to is Central's own record: no Player is sent it, so a Player on
    an older release reads the state (bench of 2026-12-13: it refused the whole state, ValidationError,
    and dropped its session for each Show now of photos Central was preparing), and reads nothing
    wanted there, no trouble; the span no photo can be placed in still reaches it. Mutation probes:
    send the plan whole (`sent_plan`), or drop every unfilled span."""
    configuration, plan = after_end_plan()
    plan = plan.model_copy(update={"unfilled": (
        UnfilledSpan(output_id="HDMI-A-1", start=0, end=10, on_its_way=True),
        UnfilledSpan(output_id="HDMI-A-1", start=10, end=20))})
    with pytest.raises(ValidationError, match="Extra inputs"):
        _PlanBeforeOnItsWay.model_validate(plan.model_dump(mode="json"))     # the older model is closed
    state = project_state({"configuration": configuration, "plan": plan, "commits": (), "revocations": ()}, ())
    older = _PlanBeforeOnItsWay.model_validate(state["plan"], strict=False)
    assert [(span.start, span.end) for span in older.unfilled] == [(10, 20)]
    sent = {**state, "delivery_id": "1" * 32, "delivery_sequence": 1, "server_time": 0.0}
    assert PlayerService._state(sent).plan.unfilled == (UnfilledSpan(output_id="HDMI-A-1", start=10, end=20),)


def test_a_photo_on_its_way_reaches_no_player_through_its_session(registry):
    """Through Central's session socket: the plan offer holds a span a photo is on its way to and one
    no photo can be placed in; the Player is sent the second alone. Mutation probe: project the
    plan as offered (central/player_control_protocol.py `project_state`)."""
    player, _, _ = enroll(registry)
    frame(registry, "portrait")
    registry.bind("portrait", node_of(registry, player["player_id"]), "HDMI-A-1",
                  expected_generation=0, by="console")
    save_position(registry, "portrait", PORTRAIT_ON_WIDE)
    binding = registry.bindings_for(player["player_id"], player["authority_epoch"])[0]
    now = registry.clock.utc()
    plan = Plan(plan_id="plan", revision=1, player_id=player["player_id"],
                authority_epoch=player["authority_epoch"], issued_at=now, valid_from=now,
                valid_until=now + 20, bindings=(binding,), layers=(),
                unfilled=(UnfilledSpan(output_id=binding.output_id, start=now, end=now + 10, on_its_way=True),
                          UnfilledSpan(output_id=binding.output_id, start=now + 10, end=now + 20)))
    with registry.db.transaction() as conn:
        Coordinator(registry.db, registry.clock)._offer(conn, plan, {})
    app = create_app(registry.db, registry.clock, ADMIN)
    offer = {"authority_epoch": player["authority_epoch"], "schemas": [2], "capabilities": []}
    with TestClient(app) as client:
        assert client.post("/v1/player/hello", json=offer,
                           headers={"Authorization": "Bearer " + player["token"]}).status_code == 200
        sent = player_state(client, player["token"])["plan"]["unfilled"]
    assert sent == [{"output_id": binding.output_id, "start": now + 10, "end": now + 20}]


def _fields_sent(model: type, found: dict[str, list[str]]) -> dict[str, list[str]]:
    """Each model reachable from `model`, by name, with the wire names of its fields."""
    if model.__name__ not in found:
        found[model.__name__] = sorted(info.alias or name for name, info in model.model_fields.items())
        for info in model.model_fields.values():
            for inner in _models_in(info.annotation):
                _fields_sent(inner, found)
    return found


def _models_in(annotation) -> list[type]:
    if isinstance(annotation, type) and issubclass(annotation, Model):
        return [annotation]
    return [model for argument in typing.get_args(annotation) for model in _models_in(argument)]


# What every Player Central serves reads of the state, model by model: each Model is closed to unknown
# fields, so a field added inside the state is refused, the whole state with it, by every Player whose
# release predates it. Central's own records are left out of what it sends (`sent_plan`).
_EVERY_PLAYER_READS = {
    "PlayerConfiguration": ["authority_epoch", "bindings", "configuration_revision", "enabled_outputs",
                            "player_id", "protocol"],
    "OutputBinding": ["calibration", "configuration_revision", "display_mm", "frame_id", "generation",
                      "lighting", "output_id"],
    "Calibration": ["fit", "revision"],
    "PositionBox": ["height", "left", "mode", "top", "width"],
    "FrameLighting": ["lights", "mat_depth_mm", "paper"],
    "WashLight": ["kind", "light", "lux", "reference", "tint"],
    "AtFull": ["kind"],
    "Tint": ["blue", "green", "red"],
    "AtReading": ["kind", "lux"],
    "FarLight": ["from_degrees", "kind", "light", "lux", "reference", "softness_degrees", "steep_degrees",
                 "tint"],
    "CloseLight": ["across_mm", "inner_beam_degrees", "kind", "light", "lux", "out_mm", "outer_beam_degrees",
                   "reference", "tint", "up_mm"],
    "Paper": ["ink_density", "profile", "whiteness"],
    "Plan": ["authority_epoch", "bindings", "continuations", "issued_at", "layers", "plan_id", "player_id",
             "protocol", "revision", "unfilled", "valid_from", "valid_until"],
    "Layer": ["admission_order", "after_end", "assignment_id", "awaits_grant", "binding_generation", "crop", "end",
              "fade_in", "fade_out", "frame_id", "media_origin", "opacity", "output_id", "presentation", "priority",
              "required", "root_order", "run_id", "start", "variant"],
    "Variant": ["asset_id", "duration", "height", "media_type", "recipe_id", "sha256", "size", "width"],
    "PhotoCrop": ["offset"],
    "UnfilledSpan": ["end", "output_id", "start"],
    "Continuation": ["fade_in", "fade_out", "lead", "output_id", "photos", "run_id", "seconds", "start", "until"],
    "Commit": ["assignment_ids", "authority_epoch", "committed_at", "plan_id", "readiness_sequence", "revision"],
    "Revocation": ["assignment_ids", "authority_epoch", "mode", "plan_id", "revision", "sequence"],
}
_CENTRALS_OWN = {"UnfilledSpan": ["on_its_way"]}     # never sent (`sent_plan`)
_NEGOTIATED = {     # only to a Player that offered it
    SCENE_PACE: {"Layer": ["ends_early"], "Continuation": ["keeps_steps"]},
    SPARE_PHOTOS: {"Continuation": ["spares"], "SparePhoto": ["after_end", "crop", "spare_id", "variant"]},
    RESTING_SHOWS: {"Plan": ["resting"], "DarkSpan": ["start", "until"], "RestingShow": [
        "dark", "fade_in", "fade_out", "lead", "output_id", "picture", "run_id", "seconds", "spares", "until"]},
}


def test_a_player_is_sent_only_what_every_player_reads():
    """The class of the bench's refusal (2026-12-13): the fields of the state Central sends are the ones
    every Player it serves reads, Central's own records apart. A field added inside the state fails
    here: send it only to a session that negotiated it (contracts/player_control.py CAPABILITIES),
    or leave it out of what is sent as Central's own, then record it here. Mutation probe: add a
    field to `UnfilledSpan` -> it fails."""
    found: dict[str, list[str]] = {}
    for model in (PlayerConfiguration, Plan, Commit, Revocation):
        _fields_sent(model, found)
    assert set(_NEGOTIATED) == set(CAPABILITIES)
    apart = [_CENTRALS_OWN, *_NEGOTIATED.values()]
    sent = {name: [field for field in fields if not any(field in each.get(name, []) for each in apart)]
            for name, fields in found.items()}
    assert {name: fields for name, fields in sent.items() if fields} == _EVERY_PLAYER_READS


def paced_plan() -> tuple[PlayerConfiguration, Plan]:
    """A looping video and a continuation that keeps its steps, beside a photo."""
    configuration, plan = after_end_plan()
    kept, _ending, overlay = plan.layers
    clip = kept.model_copy(update={"after_end": "leave_as_is", "ends_early": "loop", "variant": (
        kept.variant.model_copy(update={"media_type": "video/mp4", "duration": 4.0}))})
    return configuration, plan.model_copy(update={"layers": (clip, overlay), "continuations": (Continuation(
        output_id="HDMI-A-1", run_id="run-1", photos=("kept",), start=20, seconds=5, keeps_steps=True),)})


def test_a_scenes_pace_reaches_only_a_player_that_reads_it():
    """Decision 0054: a Player on an older release is sent neither field, so it reads the whole state
    (it keeps a video's last picture); one that offered `scene_pace` is sent both. Mutation probe:
    send the plan whole to every Player (central/player_control_protocol.py `sent_plan`)."""
    configuration, plan = paced_plan()
    delivery = {"configuration": configuration, "plan": plan, "commits": (), "revocations": ()}
    older = json.dumps(project_state(delivery, ()))
    assert "ends_early" not in older and "keeps_steps" not in older
    sent = {**project_state(delivery, (SCENE_PACE,)), "delivery_id": "1" * 32, "delivery_sequence": 1,
            "server_time": 0.0}
    assert PlayerService._state(sent).plan == plan


def test_spare_photos_reach_only_a_player_that_reads_them():
    """Decision 0056: a Player on an older release repeats the plan's own photos, whichever other field
    it reads. Mutation probe: send `spares` to every Player (`sent_plan`)."""
    configuration, plan = after_end_plan()
    kept = plan.layers[0]
    spare = SparePhoto(spare_id="spare-1", crop=kept.crop,
                       variant=kept.variant.model_copy(update={"asset_id": "shown-before"}))
    plan = plan.model_copy(update={"continuations": (Continuation(
        output_id="HDMI-A-1", run_id="run-1", photos=("kept",), start=20, seconds=5, spares=(spare,)),)})
    delivery = {"configuration": configuration, "plan": plan, "commits": (), "revocations": ()}
    for reads in ((), (SCENE_PACE,)):
        assert "spare" not in json.dumps(project_state(delivery, reads))
    for reads in ((SPARE_PHOTOS,), (SCENE_PACE, SPARE_PHOTOS)):
        sent = {**project_state(delivery, reads), "delivery_id": "1" * 32, "delivery_sequence": 1,
                "server_time": 0.0}
        assert PlayerService._state(sent).plan == plan


@pytest.mark.parametrize(("offered", "reads"), [((), ()), (("scene_pace", "newer"), ("scene_pace",))])
def test_central_sends_by_what_the_player_offered(registry, offered, reads):
    """Judged by this Central's own list at each send, not by what an older Central selected."""
    player, _, _ = enroll(registry)
    registry.control_hello(player["player_id"], ControlHello(
        authority_epoch=player["authority_epoch"], schemas=(2,), capabilities=offered))
    with registry.db.transaction() as conn:
        assert registry.control_reads_in(conn, player["player_id"]) == frozenset(reads)
