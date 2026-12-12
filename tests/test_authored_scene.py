"""PostgreSQL atomicity checks for authored Scene adoption."""

import pytest
from support.devices import node_of
from test_authored_media import setup_source

from central.coordination import Coordinator
from central.registry import RegistryError
from central.runtime import Contribution, Runtime, Scene


def bound_portrait_frame(registry, frame_id: str = "left") -> None:
    """A portrait Frame bound full screen to a 1080 x 1920 Output: its Frame output is known, so
    photos can be authored onto it (frame box run fb-8)."""
    from support.frames import frame_create
    from test_registry import enroll

    registry.create_frame(frame_create(frame_id), by="console")
    player, _, _ = enroll(registry, count=1, size=(1080, 1920))
    registry.bind(frame_id, node_of(registry, player["player_id"]), "HDMI-A-1", expected_generation=0, by="console")


@pytest.fixture(autouse=True)
def persistent_frame(registry):
    bound_portrait_frame(registry)


def authored_scene(asset_id: str, *, source_refs=(), revision=1):
    return Scene(scene_id="authored-scene", revision=revision, contributions=(Contribution(
        target="frame:left", asset_refs=(asset_id,) if not source_refs else (),
        source_refs=source_refs),))


def count_authored(registry):
    """How many library photo ids the saved Runtime's Scenes name (decision 0034: authoring
    stores nothing else)."""
    from central.runtime_store import RuntimeStore

    return len(RuntimeStore(registry.db, registry.clock).read().authored_asset_ids())


def test_authored_scene_commit_is_atomic_and_idempotent(registry):
    repo, spec, originals = setup_source(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    scene = authored_scene(originals[0].asset_id)

    result = coordinator.configure_authored_scene(scene, spec.source_ref, (originals[0].asset_id,), by="console")
    assert result == {"scene": scene.model_dump(mode="json"),
                      "earlier_version": {"playing": [], "waiting": []},
                      "asset_refs": [originals[0].asset_id], "created": 0}
    assert coordinator.runtime.read().export_state()["scenes"][scene.scene_id] == scene.model_dump(mode="json")
    assert count_authored(registry) == 1

    retry = coordinator.configure_authored_scene(scene, spec.source_ref, (originals[0].asset_id,), by="console")
    assert retry["created"] == 0
    assert count_authored(registry) == 1


def test_runtime_failure_rolls_back_authored_rows_and_snapshot(registry, monkeypatch):
    repo, spec, originals = setup_source(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    baseline = Scene(scene_id="baseline", contributions=(Contribution(target="frame:left",
                                                                        asset_refs=("old",)),))
    coordinator.runtime.command("set_scene", baseline, by="console")
    before = coordinator.runtime.read().export_state()

    def fail_set_scene(self, scene):
        raise RuntimeError("injected runtime failure")

    monkeypatch.setattr(Runtime, "set_scene", fail_set_scene)
    with pytest.raises(RuntimeError, match="injected runtime failure"):
        coordinator.configure_authored_scene(authored_scene(originals[0].asset_id),
                                             spec.source_ref, (originals[0].asset_id,), by="console")
    assert count_authored(registry) == 1      # the baseline's "old" alone
    assert coordinator.runtime.read().export_state() == before


def test_authored_scene_requires_exact_asset_refs_and_no_live_refs(registry):
    repo, spec, originals = setup_source(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    with pytest.raises(RegistryError, match="invalid_authored_scene"):
        coordinator.configure_authored_scene(authored_scene(originals[0].asset_id), spec.source_ref, (), by="console")
    with pytest.raises(RegistryError, match="invalid_authored_scene"):
        coordinator.configure_authored_scene(
            authored_scene(originals[0].asset_id, source_refs=(spec.source_ref,)),
            spec.source_ref, (originals[0].asset_id,), by="console")
    assert count_authored(registry) == 0


def test_authored_scene_preserves_media_membership_checks(registry):
    repo, spec, originals = setup_source(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    missing = "asset-never-seen"
    with pytest.raises(RegistryError, match="authored_asset_not_found"):
        coordinator.configure_authored_scene(authored_scene(missing), spec.source_ref, (missing,), by="console")
    with pytest.raises(RegistryError, match="source_not_found"):
        coordinator.configure_authored_scene(authored_scene(originals[0].asset_id),
                                             "unknown:1", (originals[0].asset_id,), by="console")
    assert count_authored(registry) == 0


def test_atomic_scene_api_validates_authority_and_commits_complete_request(registry):
    from test_authored_media import ADMIN, client_for

    _, spec, originals = setup_source(registry)
    scene = authored_scene(originals[0].asset_id)
    body = dict(scene=scene.model_dump(mode="json"), source_ref=spec.source_ref,
                asset_ids=[originals[0].asset_id])
    route = f"/v1/operator/scenes/{scene.scene_id}/authored"
    with client_for(registry) as client:
        assert client.put(route, json=body).status_code == 401
        assert count_authored(registry) == 0
        headers = {"Authorization": "Bearer " + ADMIN}
        assert client.put(route.replace(scene.scene_id, "wrong-id"), headers=headers,
                          json=body).status_code == 422
        assert count_authored(registry) == 0
        response = client.put(route, headers=headers, json=body)
        assert response.status_code == 200
        assert response.json()["created"] == 0
        assert count_authored(registry) == 1
        assert Coordinator(registry.db, registry.clock).runtime.read().export_state()["scenes"][scene.scene_id] == body["scene"]


def test_refresh_membership_change_serializes_before_atomic_scene(registry, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from contextlib import contextmanager
    from threading import Event

    repo, spec, originals = setup_source(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    entered = Event()
    original_edit = coordinator.runtime.edit

    @contextmanager
    def observed_edit(conn, *, by, command):
        with original_edit(conn, by=by, command=command) as runtime:
            entered.set()
            yield runtime

    monkeypatch.setattr(coordinator.runtime, "edit", observed_edit)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with repo.transaction() as conn:
            future = executor.submit(coordinator.configure_authored_scene,
                                     authored_scene(originals[0].asset_id),
                                     spec.source_ref, (originals[0].asset_id,), by="console")
            assert entered.wait(2), "composite operation did not enter its Runtime transaction"
            with pytest.raises(TimeoutError):
                future.result(timeout=.1)
            # A completed check's sweep, committed while the authoring waits on the media lock.
            conn.execute("DELETE FROM photo_pool_rows WHERE asset_id=%s", (originals[0].asset_id,))
        with pytest.raises(RegistryError, match="authored_asset_not_member"):
            future.result(timeout=3)
    assert count_authored(registry) == 0
    assert coordinator.runtime.read().export_state()["scenes"] == {}


def test_an_authored_scene_plans_from_its_photos_current_facts(registry):
    """Decision 0034: a Scene keeps its photo ids, and planning reads their current facts from
    the library (`MediaRepository.authored_in` over `Runtime.authored_asset_ids`), never a copy
    from the save. Mutation probe: read the facts the save saw (a copy kept at save time) -> the
    photo's changed size is stale and this test fails."""
    repo, spec, originals = setup_source(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    photo = originals[0]
    coordinator.configure_authored_scene(authored_scene(photo.asset_id), spec.source_ref,
                                         (photo.asset_id,), by="console")
    with registry.db.transaction() as conn:   # the photo's facts change after the save
        conn.execute("UPDATE library_assets SET width=width*2,height=height*2,taken_at=42 "
                     "WHERE asset_id=%s", (photo.asset_id,))
    with registry.db.transaction() as conn:
        authored = coordinator.media.authored_in(conn, coordinator.runtime.read().authored_asset_ids())
        assert repo.authored_in(conn, frozenset({"asset-gone"})) == {}
    candidate = authored[photo.asset_id]
    assert (candidate.original_width, candidate.original_height, candidate.captured_at) == (
        photo.width * 2, photo.height * 2, 42)
