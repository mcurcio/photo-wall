"""Skip, Previous and the Never show list through Central (decision 0036, As built: slice 3): each
recorded under the Coordination lock by central/infra/wall_action_store.py and applied by the next
real planning pass (central/coordination.py, central/planner.py). A layer Central offered never
changes under its id: an action withdraws it and its successor carries `successor_id`.

Mutation probes (each undone by reversing the edit): drop `avoid` from the successor slot -> the
skipped photo comes back (killed by tests/test_planner_wall_actions.py's one-photo case: here the
line has already moved past it, so this file's skip test survives that probe); ignore `Slot.prefer` -> Previous takes the line's next; drop the
`ON CONFLICT` on `frame_skips` -> the double tap raises; compare `listed_at` the wrong way -> the
earlier Run's hand-placed photo goes at once; leave the entry in `actions_in` after Show again -> the
photo stays out of the pool.
"""
from __future__ import annotations

import hashlib
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from support.frame_media import seed_variant
from support.measured_photos import measure_all
from support.photo_pools import photo, seed_pool
from test_coordination import setup_players
from test_registry import ADMIN

from central.actor import encode
from central.app import create_app
from central.coordination import Coordinator
from central.frame_status.model import OverrideKind
from central.infra.operator_session_store import PgOperators
from central.infra.shown_history_store import PgShownHistory
from central.infra.wall_action_store import PgWallActions
from central.planner import Projection
from central.runtime import Contribution, Scene
from central.wall_action_routes import (
    NEVER_SHOW_ENTRY_PATH,
    NEVER_SHOW_PATH,
    PAUSES_PATH,
    SKIPS_PATH,
)
from central.wall_actions.model import FrameNow
from central.wall_actions.policy import successor_id
from central.wall_actions.ports import WallActionRefused

pytestmark = pytest.mark.db

BY = "person:op_abcdefghijklmnop"
AUTH = {"Authorization": f"Bearer {ADMIN}"}
CYCLE = 60
FIRST_SKIP = UUID("00000000-0000-4000-8000-0000000000a1")
SECOND_SKIP = UUID("00000000-0000-4000-8000-0000000000a2")


def wall(registry, *, photos: int = 8, authored: tuple[str, ...] = (),
         cycle: float = CYCLE) -> tuple[Coordinator, PgWallActions, list]:
    """Two Frames ("frame-0", "frame-1"), each on its own Player, a pool of `photos` measured and
    prepared photos, and a Scene playing on both from now, a turn every `cycle` seconds (frame-0
    hand-placed with the photos named by `authored`, by index): planned and offered once."""
    setup_players(registry, count=2)
    pool = [photo(f"p{index}", taken_at=registry.clock.utc() - index, width=2160, height=3840)
            for index in range(photos)]
    seed_pool(registry, "library:1", pool)
    measure_all(registry, pool)
    for item in pool:
        seed_variant(registry, item.asset_id, hashlib.sha256(item.asset_id.encode()).hexdigest())
    coordinator = Coordinator(registry.db, registry.clock)
    hand = tuple(pool[int(index)].asset_id for index in authored)
    coordinator.runtime.command("set_scene", Scene(scene_id="wall", loop=True, cycle_seconds=cycle, contributions=(
        Contribution(target="frame:frame-0", kind="media",
                     **({"asset_refs": hand} if hand else {"source_refs": ("library:1",)})),
        Contribution(target="frame:frame-1", kind="media", source_refs=("library:1",)))), by="console")
    coordinator.runtime.command("activate", "wall", "now-1", registry.clock.utc(), by="console")
    coordinator.advance()
    return coordinator, PgWallActions(registry.db, registry.clock), pool


def now_of(registry, actions: PgWallActions, frame_id: str) -> FrameNow:
    with registry.db.read_snapshot() as conn:
        return actions.frames_now_in(conn, registry.clock.utc())[frame_id]


def planned_on(projection: Projection, frame_id: str, asset_id: str, before: float) -> list:
    return [entry for entry in projection.plan
            if entry.frame_id == frame_id and entry.asset_id == asset_id and entry.start < before]


def test_skip_offers_a_successor_and_holds_the_photo_off_other_frames(registry):
    coordinator, actions, _ = wall(registry)
    registry.clock.advance(5)
    before = now_of(registry, actions, "frame-0").photo
    accepted = actions.skip("frame-0", uuid4(), "skip", by=BY)
    assert (accepted.skipped, accepted.duplicate) == (before.assignment_id, False)
    projection = coordinator.advance().projection
    after = now_of(registry, actions, "frame-0").photo
    assert after.assignment_id == successor_id(before.assignment_id, str(accepted.skip_id))
    assert after.asset_id != before.asset_id
    assert (after.start, after.end) == (registry.clock.utc(), before.end)
    # Never on two Frames at once while the Player swaps: the other Frame takes it only after.
    assert planned_on(projection, "frame-1", before.asset_id, after.end) == []
    # The next pass keeps the successor as it was offered.
    registry.clock.advance(1)
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo == after


def test_skip_holds_the_photo_off_the_frames_next_turn(registry):
    """The live map's bench: a pool of 4, 28 s turns, Skip 1 and then Skip 2 of its replacement X4.
    The first pass had offered a later turn of frame-0 holding X4; the turn after Skip 2's successor
    is that turn, and it shows another photo, under a new id that stays once it plays; Frame-1 holds the
    pool's other photos then, so it is never left blank for want of one. Mutation probes: keep the next
    turn's lock in `_after_successor` -> X4 shows again; drop step 5's `pass_over` photo in
    central/wall_plan/assignment.py `_repeat_or_unfilled` -> that turn is unfilled."""
    turn = 28
    coordinator, actions, _ = wall(registry, photos=4, cycle=turn)
    start = registry.clock.utc()
    registry.clock.advance(23)                       # less than half a turn left: to the next turn's end
    skipped = now_of(registry, actions, "frame-0").photo
    actions.skip("frame-0", FIRST_SKIP, "skip", by=BY)
    coordinator.advance()
    replacing = now_of(registry, actions, "frame-0").photo
    assert (replacing.start, replacing.end) == (start + 23, start + 2 * turn)
    with registry.db.read_snapshot() as conn:
        photos = {row["assignment_id"]: row["asset_id"] for row in conn.execute(
            "SELECT assignment_id, asset_id FROM photo_selections").fetchall()}
        holding = [layer for layer in _offered(conn) if layer.frame_id == "frame-0"
                   and photos.get(layer.assignment_id) == replacing.asset_id
                   and layer.start in (start + 2 * turn, start + 3 * turn)]
    assert holding, "the bench's precondition: a later offered turn holds X4"
    offered = holding[0]
    # Skip 2 inside the replacement, its successor ending where that offered turn starts.
    registry.clock.advance((7 if offered.start == start + 2 * turn else 22))
    second = actions.skip("frame-0", SECOND_SKIP, "skip", by=BY)
    assert second.skipped == replacing.assignment_id
    coordinator.advance()
    successor = now_of(registry, actions, "frame-0").photo
    assert successor.end == offered.start
    assert successor.asset_id not in {skipped.asset_id, replacing.asset_id}
    renamed = successor_id(offered.assignment_id, str(second.skip_id))
    with registry.db.read_snapshot() as conn:
        now_offered = {layer.assignment_id for layer in _offered(conn)}
    assert offered.assignment_id not in now_offered and renamed in now_offered
    registry.clock.advance(successor.end + 1 - registry.clock.utc())
    coordinator.advance()
    following = now_of(registry, actions, "frame-0").photo
    assert following.assignment_id == renamed
    assert following.asset_id != replacing.asset_id


def test_previous_prefers_the_earlier_photo(registry):
    coordinator, actions, _ = wall(registry)
    first = now_of(registry, actions, "frame-0").photo
    with registry.db.transaction() as conn:
        assert PgShownHistory().record_presented_in(conn, first.assignment_id, first.start, by="node")
    registry.clock.advance(CYCLE + 5)
    coordinator.advance()
    second = now_of(registry, actions, "frame-0")
    assert second.photo.asset_id != first.asset_id and second.previous == first.asset_id
    accepted = actions.skip("frame-0", uuid4(), "previous", by=BY)
    coordinator.advance()
    back = now_of(registry, actions, "frame-0").photo
    assert back.assignment_id == successor_id(second.photo.assignment_id, str(accepted.skip_id))
    assert back.asset_id == first.asset_id


def test_same_request_id_is_one_skip(registry):
    _, actions, _ = wall(registry)
    request = uuid4()
    first = actions.skip("frame-0", request, "skip", by=BY)
    again = actions.skip("frame-0", request, "skip", by=BY)
    assert (again.skip_id, again.skipped, again.duplicate) == (first.skip_id, first.skipped, True)
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM frame_skips").fetchone()["n"] == 1


def test_never_show_withdraws_and_never_places_again(registry):
    coordinator, actions, _ = wall(registry)
    with registry.db.read_snapshot() as conn:
        offered = {layer.assignment_id: layer for layer in _offered(conn)}
        photos = {row["assignment_id"]: row["asset_id"] for row in conn.execute(
            "SELECT assignment_id, asset_id FROM photo_selections").fetchall()}
    now = registry.clock.utc()
    later = min((layer for layer in offered.values() if layer.frame_id == "frame-0" and layer.start > now),
                key=lambda layer: layer.start)
    listed = photos[later.assignment_id]
    added = actions.never_show(listed, uuid4(), by=BY)
    assert (added.entry.asset_id, added.skipped_on, added.stays_on, added.duplicate) == (listed, (), (), False)
    projection = coordinator.advance().projection
    with registry.db.read_snapshot() as conn:
        now_offered = {layer.assignment_id for layer in _offered(conn)}
    assert later.assignment_id not in now_offered
    assert successor_id(later.assignment_id, str(added.entry.entry_id)) in now_offered
    assert [entry for entry in projection.plan if entry.asset_id == listed and entry.start >= now] == []
    assert actions.never_show(listed, uuid4(), by=BY).duplicate


def test_never_show_skips_the_photo_on_screen(registry):
    coordinator, actions, _ = wall(registry)
    shown = now_of(registry, actions, "frame-0").photo
    added = actions.never_show(shown.asset_id, uuid4(), by=BY)
    assert (added.skipped_on, added.stays_on) == (("frame-0",), ())
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo.asset_id != shown.asset_id


def test_never_show_waits_for_the_next_run_on_a_secured_photo(registry):
    coordinator, actions, pool = wall(registry, authored=("0", "1"))
    shown = now_of(registry, actions, "frame-0").photo
    assert shown.secured and shown.asset_id == pool[0].asset_id
    with pytest.raises(WallActionRefused) as refused:
        actions.skip("frame-0", uuid4(), "skip", by=BY)
    assert (refused.value.code, refused.value.frame_id) == ("secured", "frame-0")
    registry.clock.advance(5)
    added = actions.never_show(shown.asset_id, uuid4(), by=BY)
    assert (added.skipped_on, added.stays_on) == ((), ("frame-0",))
    coordinator.advance()
    registry.clock.advance(CYCLE)     # the Run's next turn keeps its hand-placed photo
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo.asset_id == pool[0].asset_id
    # The next Run of the Scene starts with the listing in force: the photo is avoided.
    coordinator.runtime.command("activate", "wall", "now-2", registry.clock.utc(), by="console", repeat="restart")
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo.asset_id == pool[1].asset_id


def test_show_again_returns_the_photo_to_the_pool(registry):
    coordinator, actions, pool = wall(registry, photos=3)
    listed = pool[2].asset_id
    added = actions.never_show(listed, uuid4(), by=BY)
    projection = coordinator.advance().projection
    assert listed not in {entry.asset_id for entry in projection.plan}
    actions.show_again(added.entry.entry_id, by=BY)
    with pytest.raises(WallActionRefused) as refused:
        actions.show_again(added.entry.entry_id, by=BY)
    assert refused.value.code == "not_listed"
    assert actions.never_show_list().entries == ()
    projection = coordinator.advance().projection
    assert listed in {entry.asset_id for entry in projection.plan}
    with registry.db.read_snapshot() as conn:
        kinds = [row["kind"] for row in conn.execute(
            "SELECT kind FROM events WHERE kind IN ('never-show', 'show-again') ORDER BY id").fetchall()]
    assert kinds == ["never-show", "show-again"]


def test_who_listed_and_who_paused_is_served_by_name(registry):
    """Who acted is served with the override and the Never show entry by the name the identity provider
    last stated for that operator (decision 0035's `operators`), never only as `person:<id>`; None when
    Central knows no name for the actor (the console then says "someone").

    Mutation probe: serve `by_name` as None in `operator_names_in` -> fails."""
    from test_frame_status_store import _status
    matt = PgOperators(registry.db, registry.clock).seen(
        issuer="https://id.example", subject="matt", kind="person", name="Matt", by="central")
    by = encode("person", matt.operator_id)
    _, actions, _ = wall(registry)
    paused = actions.pause(("frame-1",), uuid4(), 3600, by=by)
    listed = actions.never_show(now_of(registry, actions, "frame-0").photo.asset_id, uuid4(), by=by)
    assert (listed.entry.by, listed.entry.by_name) == (by, "Matt")
    (pause,) = [each for each in _status(registry).home().overrides if each.kind is OverrideKind.PAUSE]
    assert (pause.id, pause.by, pause.by_name) == (str(paused.pause_id), by, "Matt")
    unknown = actions.never_show(now_of(registry, actions, "frame-1").photo.asset_id, uuid4(), by=BY)
    assert (unknown.entry.by, unknown.entry.by_name) == (BY, None)
    # Both listed at the one instant of the manual clock: the list's order between them is the entry ids'.
    assert {(entry.by, entry.by_name) for entry in actions.never_show_list().entries} == {(BY, None), (by, "Matt")}


def test_the_routes_answer_each_command_and_its_refusal(registry):
    """The operator routes (central/wall_action_routes.py): a refusal is `{"error", "frame_id"}` with its
    code's status, a body that does not read is `invalid`, a pause outside its range `pause_length`."""
    _, actions, _ = wall(registry, authored=("0",))
    request = str(uuid4())
    with TestClient(create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)) as client:
        refused = client.post(SKIPS_PATH.format(frame_id="frame-0"), headers=AUTH,
                              json={"request_id": request, "kind": "skip"})
        assert (refused.status_code, refused.json()) == (409, {"error": "secured", "frame_id": "frame-0"})
        accepted = client.post(SKIPS_PATH.format(frame_id="frame-1"), headers=AUTH,
                               json={"request_id": request, "kind": "skip"})
        assert accepted.status_code == 200 and accepted.json()["duplicate"] is False
        unknown = client.post(SKIPS_PATH.format(frame_id="nowhere"), headers=AUTH,
                              json={"request_id": str(uuid4()), "kind": "skip"})
        assert (unknown.status_code, unknown.json()) == (404, {"error": "unknown_frame", "frame_id": "nowhere"})
        invalid = client.post(SKIPS_PATH.format(frame_id="frame-1"), headers=AUTH, json={"kind": "skip"})
        assert (invalid.status_code, invalid.json()) == (422, {"error": "invalid_wall_action"})
        short = client.post(PAUSES_PATH, headers=AUTH,
                            json={"request_id": str(uuid4()), "frame_ids": ["frame-1"], "seconds": 1})
        assert (short.status_code, short.json()) == (422, {"error": "pause_length"})
        listed = client.post(NEVER_SHOW_PATH, headers=AUTH,
                             json={"request_id": str(uuid4()), "asset_id": now_of(registry, actions, "frame-1").photo.asset_id})
        assert listed.status_code == 200
        entry = listed.json()["entry"]["entry_id"]
        assert [each["entry_id"] for each in client.get(NEVER_SHOW_PATH, headers=AUTH).json()["entries"]] == [entry]
        assert client.delete(NEVER_SHOW_ENTRY_PATH.format(entry_id=entry), headers=AUTH).status_code == 204
        gone = client.delete(NEVER_SHOW_ENTRY_PATH.format(entry_id=entry), headers=AUTH)
        assert (gone.status_code, gone.json()) == (404, {"error": "not_listed"})
        assert client.post(NEVER_SHOW_PATH, json={}).status_code == 401


def _offered(conn) -> list:
    from contracts.models import Plan
    return [layer for row in conn.execute(
        "SELECT DISTINCT ON (player_id) manifest FROM plan_offers ORDER BY player_id, revision DESC").fetchall()
        for layer in Plan.model_validate(row["manifest"]).layers]
