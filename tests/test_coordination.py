"""Real PostgreSQL coordination with explicit clocks; no physical rendering claim."""

import itertools
import math
import random
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg.types.json import Jsonb
from support.devices import node_of
from support.frame_media import seed_variant
from support.house_time import UTC_HOUSE, daily, set_house, window_program
from support.key_content_builders import face
from support.measured_photos import measure, measure_all
from support.photo_pools import photo, seed_pool
from support.position import PORTRAIT_ON_WIDE, save_position
from test_registry import SKEWED, enroll, frame

from central.coordination import (
    CoordinationError,
    CoordinationLimits,
    Coordinator,
    _continues_alike,
)
from central.planner import PlayerProposal
from central.registry import RegistryError
from central.runtime import Child, Contribution, Program, ProgramDraft, RuntimeConflict, Scene
from central.runtime_store import RuntimeStore
from central.wall_plan.order import PhotoShowing
from central.wall_plan.selection import SceneSelection
from contracts.continuation import continuation_layers
from contracts.models import (
    CarriedPhoto,
    Continuation,
    Failure,
    Observation,
    Readiness,
    SparePhoto,
    Variant,
)
from contracts.photo_crop import CENTRED
from contracts.player_control import ControlHello


def setup_players(registry, count=2):
    players = []
    for i in range(count):
        player, key, _ = enroll(registry)
        frame_id = f"frame-{i}"
        frame(registry, frame_id)
        registry.bind(frame_id, node_of(registry, player["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
        save_position(registry, frame_id, PORTRAIT_ON_WIDE)
        players.append(player)
    return players


def future_program(coordinator, program_id, scene_id, starts, ends):
    """A Program whose first window starts `starts - now` seconds from now, as a Program created
    at `starts`' distance before it: windows start on a minute, so the start moves up to the
    minute and the test clock moves by the same amount first. Returns that shift (seconds)."""
    aligned = math.ceil(starts / 60) * 60
    shift = aligned - starts
    set_house(coordinator.db, UTC_HOUSE)
    coordinator.clock.advance(shift)
    coordinator.runtime.command_current(
        "create_program", window_program(program_id, scene_id, aligned, math.ceil(ends / 60) * 60), by="console")
    return shift


def schedule(coordinator, frames, *, starts=1010, media=False, cycle=60):
    """The Scene "scheduled" on `frames` from `starts`: Show now at `starts` when it is not in the
    future, else a Program (`future_program`: a start of 1010 becomes 1020, the clock at 1010)."""
    coordinator.runtime.command("set_scene", Scene(scene_id="scheduled", loop=True, cycle_seconds=cycle,
        contributions=tuple(Contribution(target=f"frame:{f}", kind="media" if media else "black",
                                         source_refs=("library:1",) if media else ()) for f in frames)), by="console")
    if starts <= coordinator.clock.utc():
        coordinator.runtime.command("activate", "scheduled", "calendar", starts, by="console")
    else:
        future_program(coordinator, "calendar", "scheduled", starts, 2000)
    return coordinator.advance().projection


def report(coordinator, player, *, sequence=1, prepared=True):
    plan = coordinator.delivery(player["player_id"], player["authority_epoch"])["plan"]
    imminent = tuple(a.assignment_id for a in plan.layers if a.start <= coordinator.clock.utc() + 5
                     and a.end > coordinator.clock.utc())
    return Readiness(plan_id=plan.plan_id, revision=plan.revision, authority_epoch=plan.authority_epoch,
                     sequence=sequence, secured=imminent, prepared=imminent if prepared else (),
                     clock_uncertainty=.01, capacity_ok=True, observed_at=coordinator.clock.utc(),
                     lost_grants=())


def test_runtime_concurrent_idempotent_admission_and_restart(registry):
    store = RuntimeStore(registry.db, registry.clock)
    store.command("set_scene", Scene(scene_id="scene", loop=True), by="console")
    def activate(_):
        return RuntimeStore(registry.db, registry.clock).command("activate", "scene", "same-event", 1000, by="console")
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(activate, range(4)))
    assert len({r.run_id for r in results}) == 1
    restarted = RuntimeStore(registry.db, registry.clock)
    assert restarted.read().project(1020).runs[0].run_id == results[0].run_id
    before = restarted.read().export_state()
    restarted.read().project(1500)
    assert restarted.read().export_state() == before
    with pytest.raises(RuntimeConflict):
        restarted.command("activate", "missing", "different-event", 1000, by="console")
    assert restarted.read().export_state() == before


def test_configuration_revision_detects_independent_output_changes(registry):
    player, key, _ = enroll(registry)
    for i in range(2):
        frame(registry, f"f{i}")
        registry.bind(f"f{i}", node_of(registry, player["player_id"]), f"HDMI-A-{i+1}", expected_generation=0, by="console")
    coordinator = Coordinator(registry.db, registry.clock)
    first = coordinator.configuration(player["player_id"], 1)
    assert len(first.bindings) == 2 and first.enabled_outputs == ()
    for revision in range(1, 5):
        save_position(registry, "f0", PORTRAIT_ON_WIDE)
    high = coordinator.configuration(player["player_id"], 1)
    assert high.configuration_revision == first.configuration_revision + 1
    save_position(registry, "f1", SKEWED)
    low = coordinator.configuration(player["player_id"], 1)
    assert low.configuration_revision == high.configuration_revision + 1
    assert coordinator.configuration(player["player_id"], 1) == low
    fresh, _, _ = enroll(registry, key)
    with pytest.raises(RegistryError, match="stale_authority"):
        coordinator.configuration(player["player_id"], 1)
    assert coordinator.configuration(fresh["player_id"], 2).configuration_revision == 1


def committed_ids(delivery):
    return {a for commit in delivery["commits"] for a in commit.assignment_ids}


def layer_at(coordinator, player, start):
    plan = coordinator.delivery(player["player_id"], 1)["plan"]
    return next(layer for layer in plan.layers if layer.start == start)


def test_frames_ready_before_the_start_commit_together_before_it(registry):
    players = setup_players(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"])
    registry.clock.advance(6)
    for player in players:
        assert coordinator.delivery(player["player_id"], 1)["commits"] == ()
    first = report(coordinator, players[0])
    assert coordinator.readiness(players[0]["player_id"], first)
    assert coordinator.delivery(players[0]["player_id"], 1)["commits"] == ()
    assert coordinator.readiness(players[1]["player_id"], report(coordinator, players[1]))
    for player in players:
        [commit] = coordinator.delivery(player["player_id"], 1)["commits"]
        assert commit.committed_at == 1016 < 1020
    assert not coordinator.readiness(players[0]["player_id"], first)


def test_one_player_losing_readiness_before_the_start_loses_only_its_grant(registry):
    players = setup_players(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"])
    registry.clock.advance(6)
    for player in players:
        coordinator.readiness(player["player_id"], report(coordinator, player))
    coordinator.readiness(players[0]["player_id"], report(coordinator, players[0], sequence=2, prepared=False))
    lost, kept = (coordinator.delivery(player["player_id"], 1) for player in players)
    assert lost["commits"] == () and kept["commits"]
    assert lost["revocations"] == () and kept["revocations"] == ()
    assert skip_codes(registry) == {}
    registry.clock.advance(1)
    coordinator.readiness(players[0]["player_id"], report(coordinator, players[0], sequence=3))
    assert coordinator.delivery(players[0]["player_id"], 1)["commits"]


def test_a_member_that_lost_readiness_before_the_start_rejoins_after_it_and_the_rest_start_on_time(registry):
    """Whole-cue start is the grant's, not the start's: after the Commit, a loss withdraws that
    member's grant alone, the others start on time and it joins late when ready again
    (central/cue_start.py). Mutation probe: withdraw the whole cue on one loss."""
    players = setup_players(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"])
    registry.clock.advance(5)  # 1015: both ready before the start
    for player in players:
        coordinator.readiness(player["player_id"], report(coordinator, player))
    registry.clock.advance(4)  # 1019: the second loses readiness a second before the start
    coordinator.readiness(players[1]["player_id"], report(coordinator, players[1], sequence=2, prepared=False))
    assert coordinator.delivery(players[1]["player_id"], 1)["commits"] == ()
    [kept] = coordinator.delivery(players[0]["player_id"], 1)["commits"]
    assert kept.committed_at == 1015 and coordinator.delivery(players[0]["player_id"], 1)["revocations"] == ()
    assert skip_codes(registry) == {}
    registry.clock.advance(3)  # 1022: past the start, ready again
    coordinator.readiness(players[1]["player_id"], report(coordinator, players[1], sequence=3))
    [late] = coordinator.delivery(players[1]["player_id"], 1)["commits"]
    assert late.committed_at == 1022


def test_a_frame_ready_early_waits_for_the_deadline_and_the_other_starts_when_ready(registry):
    players = setup_players(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"])
    registry.clock.advance(6)  # 1016
    coordinator.readiness(players[0]["player_id"], report(coordinator, players[0]))
    registry.clock.advance(3)  # 1019: still before the deadline, the cue's start
    coordinator.readiness(players[0]["player_id"], report(coordinator, players[0], sequence=2))
    coordinator.advance()
    assert coordinator.delivery(players[0]["player_id"], 1)["commits"] == ()
    registry.clock.advance(1)  # 1020: the deadline, on the first report against this tick's plan
    coordinator.advance()
    coordinator.readiness(players[0]["player_id"], report(coordinator, players[0], sequence=3))
    [commit] = coordinator.delivery(players[0]["player_id"], 1)["commits"]
    assert commit.committed_at == 1020
    assert coordinator.delivery(players[1]["player_id"], 1)["commits"] == ()
    registry.clock.advance(7)
    coordinator.readiness(players[1]["player_id"], report(coordinator, players[1]))
    [late] = coordinator.delivery(players[1]["player_id"], 1)["commits"]
    assert late.committed_at == 1027
    assert skip_codes(registry) == {}


@pytest.mark.parametrize("frames", [1, 2], ids=["alone", "the other frame still down"])
def test_a_player_ready_after_the_start_and_deadline_starts_on_that_report(registry, frames):
    """The second boot of 2026-11-08: the Player came up 9 s before the deadline and was ready just
    after it; the wall stayed black until the next cue, 38 minutes later."""
    players = setup_players(registry, count=frames)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, [f"frame-{i}" for i in range(frames)])
    registry.clock.advance(30)  # 1040: past the start and the deadline of the cue at 1020
    coordinator.advance()
    assert coordinator.delivery(players[0]["player_id"], 1)["revocations"] == ()
    assert coordinator.readiness(players[0]["player_id"], report(coordinator, players[0]))
    delivery = coordinator.delivery(players[0]["player_id"], 1)
    layer = layer_at(coordinator, players[0], 1020)
    assert layer.assignment_id in committed_ids(delivery)
    assert delivery["commits"][0].committed_at == 1040
    assert layer.position(1040) == 1040 - layer.media_origin == 20


@pytest.mark.parametrize("wrong_by", [-11 * 86400, 3600], ids=["behind", "ahead"])
def test_a_player_with_a_wrong_clock_is_committed_on_when_central_heard_it(registry, wrong_by):
    """Freshness is Central's own clock on receipt: a Pi's clock compares only to itself."""
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"])
    registry.clock.advance(6)
    ready = report(coordinator, player)
    assert coordinator.readiness(player["player_id"], ready.model_copy(
        update={"observed_at": registry.clock.utc() + wrong_by}))
    assert coordinator.delivery(player["player_id"], 1)["commits"]


def test_a_ready_member_starts_at_the_deadline_beside_an_unbound_frame(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    projection = schedule(coordinator, ["frame-0", "unbound"])
    assert any(d.code == "frame_unbound" for d in projection.diagnostics)
    registry.clock.advance(6)  # 1016
    coordinator.readiness(player["player_id"], report(coordinator, player))
    assert coordinator.delivery(player["player_id"], 1)["commits"] == ()
    registry.clock.advance(3)  # 1019
    coordinator.readiness(player["player_id"], report(coordinator, player, sequence=2))
    registry.clock.advance(1)  # 1020: the deadline
    coordinator.advance()
    coordinator.readiness(player["player_id"], report(coordinator, player, sequence=3))
    delivery = coordinator.delivery(player["player_id"], 1)
    assert delivery["commits"] and delivery["revocations"] == ()
    cue = next(g for g in cohorts(registry) if g["starts_at"] == 1020)
    assert cue["status"] == "committed" and len(cue["members"]) == 2
    assert sum(owner is None for owner in cue["members"].values()) == 1


def test_late_join_has_bounded_preparation_grace_and_keeps_logical_origin(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=990)
    registry.clock.advance(2)
    ready = report(coordinator, player)
    coordinator.readiness(player["player_id"], ready)
    delivery = coordinator.delivery(player["player_id"], 1)
    assert delivery["commits"]
    first = delivery["plan"].layers[0]
    assert first.start == first.media_origin == 990 and first.position(1002) == 12


def publish_fixture_catalog(registry, digest="a" * 64, asset="original-a", *, also=()):
    """Source `library:1`'s pool becomes exactly one photo (`asset`), prepared as `digest`: a
    complete check of the pool through the store's worker side, its key content measured
    (roadmap 5a: the Planner places only measured photos), then its media variant made under the
    wall's current recipe (coordination hydrates variants from their records; the wall needs its
    Frames first). `also` names more (asset, digest) photos of the same pool, prepared the same
    way: one photo is never on two Frames at once (roadmap 5a), so a Scene on N Frames needs N
    photos. Returns the first photo's variant."""
    # 4K portrait: a 9:16 Frame full screen (Cover) on the enrolled 1920 x 1080 Output draws
    # its picture at 1920 x 3414 (its Frame output, follow-ups B1), which this photo holds.
    pool_photo = photo(asset, taken_at=registry.clock.utc(), width=2160, height=3840)
    others = [(photo(label, taken_at=registry.clock.utc(), width=2160, height=3840), other)
              for label, other in also]
    seed_pool(registry, "library:1", (pool_photo, *(item for item, _ in others)))
    measure_all(registry, (pool_photo, *(item for item, _ in others)))
    for item, other in others:
        seed_variant(registry, item.asset_id, other)
    return seed_variant(registry, pool_photo.asset_id, digest)


def test_a_scene_naming_two_sources_plays_only_their_pools_and_asks_for_their_photos(registry):
    """F-1: a contribution's photos are the union of the pools of the Sources it names, whether or
    not each pool's check completed (C7); a pool it does not name never plays."""
    setup_players(registry, count=1)
    # 4K portrait: what the 9:16 Frame on the 1920 x 1080 Output needs (its Frame output).
    family = (photo("family", taken_at=900, width=2160, height=3840),
              photo("shared", taken_at=950, width=2160, height=3840))
    garden = (family[1], photo("garden", taken_at=990, width=2160, height=3840))
    seed_pool(registry, "family:1", family)
    seed_pool(registry, "garden:1", garden, complete=False)
    seed_pool(registry, "other:1", (photo("other", taken_at=999),))
    measure_all(registry, (*family, garden[1], photo("other", taken_at=999)))
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="two", loop=True, cycle_seconds=60,
        contributions=(Contribution(target="frame:frame-0", kind="media",
                                    source_refs=("family:1", "garden:1")),)), by="console")
    coordinator.runtime.command("activate", "two", "two-start", 1000, by="console")
    projection = coordinator.advance().projection
    union = {asset.asset_id for asset in family + garden}
    # Nothing is prepared yet, so the preparation horizon requests them all and the hour's
    # plan beyond it places them tentatively; the pool it does not name never plays.
    planned = [entry.asset_id for entry in projection.plan if entry.asset_id is not None]
    assert set(planned) == union and len(planned) > len(union)
    assert {request.asset_id for request in projection.acquisitions} == union
    assert "source_missing" not in {d.code for d in projection.diagnostics}


def test_offers_protect_possible_secured_bytes_across_central_restart_and_new_query_membership(registry):
    player = setup_players(registry, count=1)[0]
    original = publish_fixture_catalog(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000, media=True)
    offered = coordinator.delivery(player["player_id"], 1)["plan"]
    first = offered.layers[0]
    assert first.variant is not None   # the offer names its variant: its pin (decision 0034)
    registry.clock.advance(31)  # Missing 30-second ACK is not permission to reroll.
    publish_fixture_catalog(registry, digest="b" * 64, asset="original-b")
    restarted = Coordinator(registry.db, registry.clock)
    restarted.advance()
    newer = restarted.delivery(player["player_id"], 1)["plan"]
    retained = next(a for a in newer.layers if a.assignment_id == first.assignment_id)
    assert retained.variant == original
    delayed = Readiness(plan_id=offered.plan_id, revision=offered.revision, authority_epoch=1,
                        sequence=1, secured=(first.assignment_id,), capacity_ok=False,
                        observed_at=registry.clock.utc(), clock_uncertainty=.01, lost_grants=())
    assert restarted.readiness(player["player_id"], delayed)
    with registry.db.transaction() as conn:
        stored = conn.execute("SELECT layer FROM assignment_locks WHERE assignment_id=%s",
                              (first.assignment_id,)).fetchone()
        assert stored["layer"]["variant"]["sha256"] == original.sha256
    assert restarted.delivery(player["player_id"], 1)["commits"] == ()


def test_stale_generation_and_unknown_feedback_cannot_create_locks(registry):
    players = setup_players(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"])
    registry.clock.advance(6)
    ready = report(coordinator, players[0])
    bogus = ready.model_copy(update={"failures": (Failure(assignment_id="unknown", code="decode"),)})
    with pytest.raises(CoordinationError, match="unknown_assignment"):
        coordinator.readiness(players[0]["player_id"], bogus)
    registry.bind("frame-0", node_of(registry, players[1]["player_id"]), "HDMI-A-2", expected_generation=1, by="console")
    with pytest.raises(CoordinationError, match="stale_binding"):
        coordinator.readiness(players[0]["player_id"], ready)
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM assignment_locks").fetchone()["n"] == 0
    assert coordinator.delivery(players[0]["player_id"], 1)["plan"] is None


def test_offer_bound_applies_backpressure_without_stopping_runtime(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock, CoordinationLimits(max_offers=1))
    schedule(coordinator, ["frame-0"], starts=1000)
    original = coordinator.delivery(player["player_id"], 1)["plan"]
    registry.clock.advance(61)
    coordinator.advance()
    assert coordinator.delivery(player["player_id"], 1)["plan"] == original
    assert coordinator.runtime.read().export_state()["now"] == registry.clock.utc()


def test_missing_ready_blob_refuses_whole_offer_but_persists_current_runtime(registry):
    player = setup_players(registry, count=1)[0]
    publish_fixture_catalog(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="scheduled", loop=True, cycle_seconds=60,
        contributions=(Contribution(target="frame:frame-0", kind="media", source_refs=("library:1",)),)), by="console")
    coordinator.runtime.command("activate", "scheduled", "calendar", 1000, by="console")
    original_offer = coordinator._offer

    def corrupt_after_planning(conn, plan, groups):
        conn.execute("UPDATE assets SET produced_size=NULL,produced_sha256=NULL "
                     "WHERE kind='media-variant'")
        original_offer(conn, plan, groups)

    # The catalog is hydrated before _offer.  Exercise the publication race so
    # a blob disappearing at that boundary refuses the whole offer atomically.
    coordinator._offer = corrupt_after_planning
    coordinator.advance()
    assert coordinator.delivery(player["player_id"], 1)["plan"] is None
    assert coordinator.runtime.read().project(1000).runs
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM plan_offers").fetchone()["n"] == 0


def test_mixed_calibrated_outputs_use_complete_plan_configuration_and_suppress_stale_calibration(registry):
    player = setup_players(registry, count=1)[0]
    frame(registry, "review-required")
    registry.bind("review-required", node_of(registry, player["player_id"]), "HDMI-A-2", expected_generation=0, by="console")
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"])
    delivered = coordinator.delivery(player["player_id"], 1)
    assert len(delivered["plan"].bindings) == 2
    assert delivered["plan"].bindings == delivered["configuration"].bindings
    registry.clock.advance(6)
    ready = report(coordinator, player)
    coordinator.readiness(player["player_id"], ready)
    assert coordinator.delivery(player["player_id"], 1)["commits"]
    save_position(registry, "frame-0", SKEWED)   # a new Position: the offered plan is stale
    stale = coordinator.delivery(player["player_id"], 1)
    assert stale["plan"] is None and stale["commits"] == ()
    coordinator.readiness(player["player_id"], ready.model_copy(update={"sequence": 2}))
    assert coordinator.delivery(player["player_id"], 1)["commits"] == ()
    coordinator.advance()
    fresh = coordinator.delivery(player["player_id"], 1)
    assert fresh["plan"].bindings == fresh["configuration"].bindings
    assert fresh["plan"].revision > delivered["plan"].revision


def start_nested_missing_cue(coordinator):
    root = Scene(scene_id="nested", loop=True, cycle_seconds=60,
        contributions=(Contribution(target="frame:frame-0", kind="black"),),
        children=(Child(scene=Scene(scene_id="short", cycle_seconds=10,
            contributions=(Contribution(target="frame:missing", kind="black"),))),))
    coordinator.runtime.command("set_scene", root, by="console")
    coordinator.runtime.command("activate", "nested", "nested-start", 1000, by="console")
    coordinator.advance()


def test_a_short_child_on_an_unbound_frame_never_holds_the_bound_frame_back(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    start_nested_missing_cue(coordinator)
    registry.clock.advance(11)
    coordinator.advance()
    coordinator.readiness(player["player_id"], report(coordinator, player))
    delivery = coordinator.delivery(player["player_id"], 1)
    assert delivery["commits"] and not delivery["revocations"]
    with registry.db.transaction() as conn:
        cues = conn.execute("SELECT status,members FROM coordination_groups WHERE starts_at=1000").fetchall()
        assert len(cues) == 1 and cues[0]["status"] == "committed" and len(cues[0]["members"]) == 2


def test_explicit_binding_cohort_change_offers_fresh_revision_for_current_state(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    start_nested_missing_cue(coordinator)
    registry.clock.advance(5)
    coordinator.advance()
    old = coordinator.delivery(player["player_id"], 1)
    frame(registry, "missing")
    registry.bind("missing", node_of(registry, player["player_id"]), "HDMI-A-2", expected_generation=0, by="console")
    save_position(registry, "missing", PORTRAIT_ON_WIDE)
    registry.clock.advance(1)
    coordinator.advance()
    current = coordinator.delivery(player["player_id"], 1)
    assert current["plan"].revision > old["plan"].revision and not current["revocations"]
    assert current["plan"].layers[0].media_origin == 1000
    coordinator.readiness(player["player_id"], report(coordinator, player))
    assert len(coordinator.delivery(player["player_id"], 1)["commits"][0].assignment_ids) == 2


# Pending cues are forecasts: an operator edit that rewrites the forecast supersedes them.

def ending_scene(scene_id="ending"):
    return Scene(scene_id=scene_id, loop=True, cycle_seconds=60, outro_seconds=10,
        contributions=(Contribution(target="frame:frame-0", kind="black"),),
        outro_contributions=(Contribution(target="frame:frame-0", kind="black", opacity=.5),))


def cohorts(registry):
    with registry.db.transaction() as conn:
        return conn.execute("SELECT id,cue_key,starts_at,members,member_ends,valid_until,status FROM coordination_groups "
                            "ORDER BY starts_at,cohort_sequence").fetchall()


def skip_codes(registry):
    """Each skipped group's code: Central skips a group only when it is superseded (its cue
    withdrawn or rewritten before it started), numbering it for its revocation."""
    with registry.db.transaction() as conn:
        return {row["id"]: "superseded" for row in conn.execute(
            "SELECT id FROM coordination_groups WHERE status='skipped' "
            "AND skip_sequence IS NOT NULL").fetchall()}


def assert_outro_plays_after_finish(registry, coordinator, player, start=1000):
    """The Run started at `start` (cycle 60) was finished 20 s in: its outro plays at start + 60."""
    coordinator.advance()  # the edit's own tick: the grown cue no longer aborts coordination
    outro = next(layer for layer in coordinator.delivery(player["player_id"], 1)["plan"].layers
                 if layer.start == start + 60)
    assert (outro.end, outro.opacity) == (start + 70, .5)
    codes = skip_codes(registry)
    # Decision 0032: the next cycle awaits no grant, so it was never a cue; the outro opens a
    # change and is one. Any earlier cohort at that instant was superseded.
    *old, new = [g for g in cohorts(registry) if g["starts_at"] == start + 60]
    assert all(codes[g["id"]] == "superseded" for g in old) and new["status"] == "pending"
    assert list(new["members"]) == [outro.assignment_id] and outro.awaits_grant
    registry.clock.advance(start + 56 - registry.clock.utc())
    coordinator.advance()
    coordinator.readiness(player["player_id"], report(coordinator, player))
    committed = {a for c in coordinator.delivery(player["player_id"], 1)["commits"] for a in c.assignment_ids}
    assert outro.assignment_id in committed
    roots = [run for run in coordinator.runtime.read().project(start + 60).runs if run.parent_id is None]
    assert roots[0].phase == "outro"


def test_operator_finish_with_outro_supersedes_the_grouped_next_cycle(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", ending_scene(), by="console")
    run_id = coordinator.runtime.command("activate", "ending", "go", 1000, by="console").run_id
    coordinator.advance()
    registry.clock.advance(20)
    coordinator.runtime.command_current("finish", run_id, by="console")
    assert_outro_plays_after_finish(registry, coordinator, player)


def test_removing_a_running_program_with_outro_supersedes_the_grouped_next_cycle(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", ending_scene(), by="console")
    set_house(registry.db, UTC_HOUSE)
    coordinator.runtime.command_current("create_program", window_program("p", "ending", 1020, 4980), by="console")
    registry.clock.advance(20)
    coordinator.advance()                       # the window starts at 1020
    registry.clock.advance(20)
    coordinator.runtime.command_current("remove_program", "p", 1, by="console")
    assert_outro_plays_after_finish(registry, coordinator, player, start=1020)


def test_scene_edit_for_an_upcoming_program_supersedes_each_affected_cue_once(registry):
    players = setup_players(registry, count=2)
    coordinator = Coordinator(registry.db, registry.clock)
    one = Scene(scene_id="s", loop=True, cycle_seconds=60,
                contributions=(Contribution(target="frame:frame-0", kind="black"),))
    coordinator.runtime.command("set_scene", one, by="console")
    future_program(coordinator, "p", "s", 1100, 1500)
    coordinator.advance()
    before = cohorts(registry)
    assert before and all(len(g["members"]) == 1 for g in before)
    coordinator.runtime.command("set_scene", one.model_copy(update={"revision": 2, "contributions": (
        *one.contributions, Contribution(target="frame:frame-1", kind="black"))}), by="console")
    coordinator.advance()
    after, codes = cohorts(registry), skip_codes(registry)
    for old in before:
        cue = [g for g in after if g["cue_key"] == old["cue_key"]]
        assert cue[0]["id"] == old["id"] and len(cue) == 2
        assert cue[0]["status"] == "skipped" and codes[old["id"]] == "superseded"
        assert cue[1]["status"] == "pending" and len(cue[1]["members"]) == 2
    assert {layer.start for layer in coordinator.delivery(players[1]["player_id"], 1)["plan"].layers
            if layer.awaits_grant} == {g["starts_at"] for g in before}
    coordinator.advance()
    assert cohorts(registry) == after  # a steady forecast reuses the new cohorts
    coordinator.runtime.command("set_scene", one.model_copy(update={"revision": 3}), by="console")
    coordinator.advance()  # back to the first membership: a third cohort, not the first one
    for old in before:
        cue = [g for g in cohorts(registry) if g["cue_key"] == old["cue_key"]]
        assert [g["status"] for g in cue] == ["skipped", "skipped", "pending"]
        assert cue[2]["members"].keys() == old["members"].keys()


def test_a_started_pending_cue_never_narrows_into_success(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="nested", loop=True, cycle_seconds=60,
        contributions=(Contribution(target="frame:frame-0", kind="black"),),
        children=(Child(scene=Scene(scene_id="blink", cycle_seconds=1,
            contributions=(Contribution(target="frame:missing", kind="black"),))),)), by="console")
    coordinator.runtime.command("activate", "nested", "nested-start", 1000, by="console")
    coordinator.advance()
    registry.clock.advance(2)
    coordinator.advance()
    coordinator.readiness(player["player_id"], report(coordinator, player))
    assert not coordinator.delivery(player["player_id"], 1)["commits"]
    assert [g["status"] for g in cohorts(registry) if g["starts_at"] == 1000] == ["pending"]


def drive(registry, coordinator, players, until, *, step=4, watch=None, since=0):
    """Tick and report readiness like live Players; return instants a watched Frame was dark.

    A step within prepare_seconds gives every cue a tick inside its commit window."""
    dark = []
    while registry.clock.utc() < until:
        registry.clock.advance(step)
        coordinator.advance()
        for sequence, player in enumerate(players):
            coordinator.readiness(player["player_id"], report(
                coordinator, player, sequence=int(registry.clock.utc() * 10) + sequence))
        now = registry.clock.utc()
        for player in (watch or ()) if now >= since else ():
            delivery = coordinator.delivery(player["player_id"], 1)
            live = {a for c in delivery["commits"] for a in c.assignment_ids}
            live -= {a for r in delivery["revocations"] for a in r.assignment_ids}
            if not any(layer.assignment_id in live for layer in delivery["plan"].layers
                       if layer.start <= now < layer.end):
                dark.append((player["player_id"], now))
    return dark


def assert_only_superseded(registry):
    assert set(skip_codes(registry).values()) <= {"superseded"}


def due_layers(registry, plan, now):
    """The plan's layers on screen now whose cue has reached its deadline."""
    with registry.db.transaction() as conn:
        cues = conn.execute("SELECT member_ends,deadline FROM coordination_groups "
                            "WHERE status!='skipped' AND deadline<=%s", (now,)).fetchall()
    due = {a for cue in cues for a, end in cue["member_ends"].items() if end > now}
    return {layer.assignment_id for layer in plan.layers if layer.start <= now and layer.assignment_id in due}


def group_events(registry, group_id):
    """The group's skip, as Central keeps it: its status and revocation number on its row."""
    with registry.db.transaction() as conn:
        return [{"code": "superseded", "cue_key": row["cue_key"], "sequence": row["skip_sequence"]}
                for row in conn.execute(
                    "SELECT cue_key,skip_sequence FROM coordination_groups WHERE id=%s "
                    "AND status='skipped' AND skip_sequence IS NOT NULL", (group_id,)).fetchall()]


def two_frame_scene():
    return Scene(scene_id="scheduled", revision=2, loop=True, cycle_seconds=60,
                 contributions=tuple(Contribution(target=f"frame:frame-{i}", kind="black") for i in (0, 1)))


def test_an_edit_inside_the_prepare_window_supersedes_a_committed_cue_and_both_frames_show_it(registry):
    players = setup_players(registry, count=2)
    coordinator = Coordinator(registry.db, registry.clock, CoordinationLimits(horizon_seconds=60))
    schedule(coordinator, ["frame-0"])
    drive(registry, coordinator, players, 1016, step=2)
    committed = next(g for g in cohorts(registry) if g["starts_at"] == 1020)
    assert committed["status"] == "committed"
    coordinator.runtime.command("set_scene", two_frame_scene(), by="console")
    dark = drive(registry, coordinator, players, 1022, step=2, watch=players, since=1020)
    dark += drive(registry, coordinator, players, 1078, watch=players)
    assert dark == [], "no Frame goes dark in the cycle"
    detail = group_events(registry, committed["id"])
    assert [(d["code"], d["cue_key"]) for d in detail] == [("superseded", committed["cue_key"])]
    assert [g["status"] for g in cohorts(registry) if g["cue_key"] == committed["cue_key"]] \
        == ["skipped", "committed"]


def test_a_player_that_fetches_the_superseding_plan_after_the_start_still_commits_it(registry):
    players = setup_players(registry, count=2)
    coordinator = Coordinator(registry.db, registry.clock, CoordinationLimits(horizon_seconds=60))
    schedule(coordinator, ["frame-0"])
    drive(registry, coordinator, players, 1016, step=2)
    committed = next(g for g in cohorts(registry) if g["starts_at"] == 1020)
    assert committed["status"] == "committed"  # frame-0 starts 1020 on this commit, offline
    coordinator.runtime.command("set_scene", two_frame_scene(), by="console")
    for _ in range(5):  # 1017..1021: the scheduler ticks; neither Player fetches or reports
        registry.clock.advance(1)
        coordinator.advance()
    for sequence, player in enumerate(players, start=20000):  # past drive()'s sequences
        assert coordinator.readiness(player["player_id"], report(coordinator, player, sequence=sequence))
    assert_only_superseded(registry)
    for player in players:
        delivery = coordinator.delivery(player["player_id"], 1)
        first = next(layer for layer in delivery["plan"].layers if layer.start == 1020)
        assert first.media_origin == 1020 and not delivery["revocations"]
        assert first.assignment_id in {a for c in delivery["commits"] for a in c.assignment_ids}


def test_a_started_cue_that_grows_takes_the_new_member_and_revokes_nothing(registry):
    players = setup_players(registry, count=3)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"])
    drive(registry, coordinator, players[:2], 1022, step=2)
    started = next(g for g in cohorts(registry) if g["starts_at"] == 1020)
    assert started["status"] == "committed"
    # No Runtime edit grows a started cue; forge the stored cohort narrower to reach the rule.
    frame_1 = layer_at(coordinator, players[1], 1020).assignment_id
    with registry.db.transaction() as conn:
        conn.execute("UPDATE coordination_groups SET members=members-%s,member_ends=member_ends-%s,"
                     "valid_until=%s WHERE id=%s",
                     (frame_1, frame_1, started["valid_until"] - 5, started["id"]))
        conn.execute("DELETE FROM execution_commits WHERE assignment_id=%s", (frame_1,))
    coordinator.runtime.command("set_scene", Scene(scene_id="other", loop=True, cycle_seconds=60,
        contributions=(Contribution(target="frame:frame-2", kind="black"),)), by="console")
    coordinator.runtime.command("activate", "other", "other-now", registry.clock.utc(), by="console")
    coordinator.advance()
    assert group_events(registry, started["id"]) == []
    grown = [g for g in cohorts(registry) if g["cue_key"] == started["cue_key"]]
    assert [g["id"] for g in grown] == [started["id"]] and frame_1 in grown[0]["members"]
    # The new member's end is merged and the cue lasts to its end, so its grant is not cut short.
    assert grown[0]["member_ends"] == started["member_ends"]
    assert grown[0]["valid_until"] == started["valid_until"]
    assert all(coordinator.delivery(p["player_id"], 1)["revocations"] == () for p in players[:2])
    assert coordinator.delivery(players[2]["player_id"], 1)["plan"].layers
    for player in players[:2]:
        coordinator.readiness(player["player_id"], report(coordinator, player, sequence=20000))
    assert frame_1 in committed_ids(coordinator.delivery(players[1]["player_id"], 1))
    assert coordinator.delivery(players[0]["player_id"], 1)["commits"]


def test_a_cue_skipped_by_the_orphan_pass_that_returns_larger_starts_a_fresh_cohort(registry):
    players = setup_players(registry, count=2)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"])
    window = coordinator.runtime.read().export_state()["programs"]["calendar"]
    skipped = next(g for g in cohorts(registry) if g["starts_at"] == 1020)
    coordinator.runtime.command_current("remove_program", "calendar", 1, by="console")
    coordinator.advance()
    assert [d["code"] for d in group_events(registry, skipped["id"])] == ["superseded"]
    coordinator.runtime.command("set_scene", two_frame_scene(), by="console")
    coordinator.runtime.command_current("create_program", Program.model_validate(window), by="console")
    registry.clock.advance(11)  # 1021: the cue starts, one member larger, with no tick before it
    coordinator.advance()
    cue = [g for g in cohorts(registry) if g["cue_key"] == skipped["cue_key"]]
    assert [g["status"] for g in cue] == ["skipped", "pending"] and len(cue[1]["members"]) == 2
    assert len(group_events(registry, skipped["id"])) == 1
    for player in players:
        coordinator.readiness(player["player_id"], report(coordinator, player))
    for player in players:
        delivery = coordinator.delivery(player["player_id"], 1)
        assert delivery["revocations"] == ()
        assert layer_at(coordinator, player, 1020).assignment_id in committed_ids(delivery)


def test_a_cue_skipped_before_this_change_takes_a_fresh_cohort_on_the_next_tick(registry):
    """The rows the retired `not_ready` skip left behind are still in a running Central."""
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"])
    registry.clock.advance(15)
    old = next(g for g in cohorts(registry) if g["starts_at"] == 1020)
    with registry.db.transaction() as conn:
        conn.execute("UPDATE coordination_groups SET status='skipped',skip_sequence=1 WHERE id=%s",
                     (old["id"],))
    assert coordinator.delivery(player["player_id"], 1)["revocations"]
    coordinator.advance()
    assert [g["status"] for g in cohorts(registry) if g["cue_key"] == old["cue_key"]] == ["skipped", "pending"]
    assert coordinator.delivery(player["player_id"], 1)["revocations"] == ()
    coordinator.readiness(player["player_id"], report(coordinator, player))
    assert coordinator.delivery(player["player_id"], 1)["commits"]


def test_a_skipped_groups_revocation_number_rises_across_skips(registry):
    """Decision 0034: a skipped group's revocation number comes from `coordination_skip_sequence`,
    so each skip's is higher than the last (the Player ignores a number at or below the last it
    took). Mutation probe: number every skip 1 -> the second revocation repeats it, this fails."""
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"])
    registry.clock.advance(15)
    numbers = []
    for _ in range(2):
        group = next(g for g in cohorts(registry) if g["starts_at"] == 1020 and g["status"] != "skipped")
        with coordinator._transaction() as conn:
            coordinator._skip_group(conn, group["id"], registry.clock.utc())
        (revocation,) = coordinator.delivery(player["player_id"], 1)["revocations"]
        numbers.append(revocation.sequence)
        coordinator.advance()   # the cue takes a fresh cohort, offered in a new revision
    assert numbers[1] > numbers[0]


def test_an_observation_sent_twice_is_taken_once_and_answered_both_times(registry):
    """Decision 0034: a Player numbers its observations once per change, in order, within its
    epoch; one at or below the show state's mark is a repeat (Central took it, then its answer was
    lost), answered alike and writing nothing; a newer one moves the mark. Mutation probe: drop
    the mark's check in `_observe` -> the repeat rewrites the show state, this fails."""
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000)
    plan = coordinator.delivery(player["player_id"], 1)["plan"]
    layer = plan.layers[0]

    def observed(sequence):
        return Observation(plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1,
                           sequence=sequence, assignment_id=layer.assignment_id,
                           observed_at=registry.clock.utc(), status="presented")

    def state():
        with registry.db.transaction() as conn:
            return dict(conn.execute("SELECT xmin::text AS version, observed_sequence FROM "
                                     "player_show_state WHERE player_id=%s",
                                     (player["player_id"],)).fetchone())

    coordinator.observe(player["player_id"], observed(2))
    taken = state()
    assert taken["observed_sequence"] == 2
    registry.clock.advance(1)
    coordinator.observe(player["player_id"], observed(2))     # sent again: answered, not written
    coordinator.observe(player["player_id"], observed(1))     # an older number: a repeat too
    assert state() == taken
    coordinator.observe(player["player_id"], observed(3))
    assert state()["observed_sequence"] == 3


@pytest.mark.parametrize("seed", range(4))
def test_once_a_player_is_ready_no_due_layer_stays_uncommitted_past_one_report(registry, seed):
    """A walk of the scheduler and two Players' reports, in any order, over a whole cycle."""
    rng = random.Random(seed)
    players = setup_players(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"])
    awake_at = {p["player_id"]: 1010 + rng.uniform(0, 40) for p in players}
    sequence, missed = 0, {p["player_id"]: set() for p in players}
    while registry.clock.utc() < 1150:
        registry.clock.advance(rng.uniform(.5, 7))
        if rng.random() < .5:
            coordinator.advance()
        now = registry.clock.utc()
        for player in rng.sample(players, k=len(players)):
            if now < awake_at[player["player_id"]] or rng.random() < .3:
                continue
            sequence += 1
            coordinator.readiness(player["player_id"], report(coordinator, player, sequence=sequence))
            delivery = coordinator.delivery(player["player_id"], 1)
            uncommitted = due_layers(registry, delivery["plan"], now) - committed_ids(delivery)
            assert not uncommitted & missed[player["player_id"]], f"uncommitted past a report at {now}"
            missed[player["player_id"]] = uncommitted
    assert_only_superseded(registry)
    assert any(g["status"] == "committed" for g in cohorts(registry))


def test_a_new_binding_supersedes_the_pending_cohort_it_replaces(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="s", loop=True, cycle_seconds=60,
        contributions=(Contribution(target="frame:frame-0", kind="black"),
                       Contribution(target="frame:late", kind="black"))), by="console")
    shift = future_program(coordinator, "p", "s", 1100, 1200)
    coordinator.advance()
    before = next(g for g in cohorts(registry) if g["starts_at"] == 1100 + shift)
    frame(registry, "late")
    registry.bind("late", node_of(registry, player["player_id"]), "HDMI-A-2", expected_generation=0, by="console")
    save_position(registry, "late", PORTRAIT_ON_WIDE)
    registry.clock.advance(90)
    drive(registry, coordinator, [player], 1110 + shift)
    assert [d["code"] for d in group_events(registry, before["id"])] == ["superseded"]
    assert_only_superseded(registry)
    assert [g["status"] for g in cohorts(registry) if g["cue_key"] == before["cue_key"]] \
        == ["skipped", "committed"]


@pytest.mark.parametrize("edit_at", [1000, 1098])
def test_moving_an_upcoming_program_end_earlier_plans_its_outro(registry, edit_at):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", ending_scene(), by="console")
    shift = future_program(coordinator, "p", "ending", 1100, 1500)      # 1140 to 1500
    old = coordinator.runtime.read().export_state()["programs"]["p"]
    coordinator.advance()
    edit_at += shift
    registry.clock.advance(max(0, edit_at - 4 - registry.clock.utc()))  # nothing starts before 1140
    drive(registry, coordinator, [player], edit_at)
    coordinator.runtime.command_current(
        "save_program", Program.model_validate(old),
        ProgramDraft(name="p", scene_id="ending", when=daily("00:19", "00:20")), by="console")      # ends 1200
    if edit_at < 1130:
        registry.clock.advance(1130 - edit_at)
    drive(registry, coordinator, [player], 1206)
    assert_only_superseded(registry)
    committed = {g["starts_at"] for g in cohorts(registry) if g["status"] == "committed"}
    assert {1140, 1200} <= committed  # the body cycle, then the outro at the window's end


def test_finishing_a_parent_with_children_never_freezes_or_misses_a_cue(registry):
    players = setup_players(registry, count=3)
    coordinator = Coordinator(registry.db, registry.clock, CoordinationLimits(horizon_seconds=60))
    coordinator.runtime.command("set_scene", Scene(scene_id="parent", loop=True, cycle_seconds=60,
        outro_seconds=10, contributions=(Contribution(target="frame:frame-0", kind="black"),),
        outro_contributions=(Contribution(target="frame:frame-0", kind="black", opacity=.5),),
        children=(
            Child(scene=Scene(scene_id="kid1", loop=True, cycle_seconds=20, outro_seconds=5,
                contributions=(Contribution(target="frame:frame-1", kind="black"),),
                outro_contributions=(Contribution(target="frame:frame-1", kind="black", opacity=.3),))),
            Child(delay_seconds=7, scene=Scene(scene_id="kid2", cycle_seconds=15,
                contributions=(Contribution(target="frame:frame-2", kind="black"),))),
        )), by="console")
    run_id = coordinator.runtime.command("activate", "parent", "go", 1000, by="console").run_id
    coordinator.advance()
    drive(registry, coordinator, players, 1020)
    coordinator.runtime.command_current("finish", run_id, by="console")
    drive(registry, coordinator, players, 1076)
    assert_only_superseded(registry)
    assert any(g["starts_at"] == 1060 and g["status"] == "committed" for g in cohorts(registry))


def test_removing_a_program_inside_its_prepare_window_withdraws_its_committed_cue(registry):
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"])
    drive(registry, coordinator, [player], 1016, step=2)
    committed = next(g for g in cohorts(registry) if g["starts_at"] == 1020)
    assert committed["status"] == "committed"
    coordinator.runtime.command_current("remove_program", "calendar", 1, by="console")
    coordinator.advance()
    assert [d["code"] for d in group_events(registry, committed["id"])] == ["superseded"]
    assert coordinator.delivery(player["player_id"], 1)["commits"] == ()
    with registry.db.transaction() as conn:
        grants = conn.execute("SELECT valid FROM execution_commits WHERE group_id=%s",
                              (committed["id"],)).fetchall()
    assert grants and not any(grant["valid"] for grant in grants)


def test_orphaned_pending_cues_are_superseded(registry):
    setup_players(registry, count=1)
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", ending_scene(), by="console")
    future_program(coordinator, "p", "ending", 1100, 1500)
    coordinator.advance()
    forecast = cohorts(registry)
    assert forecast and all(g["status"] == "pending" for g in forecast)
    coordinator.runtime.command_current("remove_program", "p", 1, by="console")
    coordinator.advance()
    codes = skip_codes(registry)
    assert all(codes[g["id"]] == "superseded" for g in forecast)
    assert all(g["status"] == "skipped" for g in cohorts(registry))
    registry.clock.advance(150)
    coordinator.advance()
    assert_only_superseded(registry)


# Roadmap 5a (slice O1): a hand-placed photo is checked at its Scene's own crop limit. A square
# photo on a 9:16 Frame crops 43.75 % of its area: it passes at 50 % and is refused at 35 %.

def square_photo_scene(registry, crop_limit=None):
    from test_authored_scene import bound_portrait_frame

    bound_portrait_frame(registry, "portrait")
    square = photo("square", taken_at=900, width=2000, height=2000)
    seed_pool(registry, "square:1", (square,))
    selection = {} if crop_limit is None else {"selection": SceneSelection(crop_limit=crop_limit)}
    scene = Scene(scene_id="hand-placed", contributions=(
        Contribution(target="frame:portrait", asset_refs=(square.asset_id,)),), **selection)
    return scene, square


def test_a_hand_placed_photo_is_authored_at_its_scenes_crop_limit(registry):
    scene, square = square_photo_scene(registry, crop_limit=0.5)
    coordinator = Coordinator(registry.db, registry.clock)
    result = coordinator.configure_authored_scene(scene, "square:1", (square.asset_id,), by="console")
    assert result["scene"]["revision"] == 1 and result["created"] == 0


def test_a_hand_placed_photo_beyond_the_default_crop_limit_is_refused(registry):
    scene, square = square_photo_scene(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    with pytest.raises(RegistryError, match="authored_incompatible"):
        coordinator.configure_authored_scene(scene, "square:1", (square.asset_id,), by="console")


def prepare(registry, photos):
    """Each photo's prepared copy ready under the current recipe, as a worker leaves it."""
    for number, item in enumerate(photos):
        seed_variant(registry, item.asset_id, f"{number + 1:064x}", width=item.width,
                     height=item.height)


def test_two_frames_of_one_shape_show_different_photos_with_their_crops(registry):
    """Roadmap 5a (slice W1), through the real advance: the wall plan puts a photo on one Frame
    at a time, offers each layer with its crop, and records each offered photo's Scene and pass.
    A 2:3 photo with a face at its left edge is cropped to keep the left (offset 0) on these
    9:16 Frames. Owner, 2026-10-11: "Never show the same photo on two frames at the same
    time"."""
    players = setup_players(registry, count=2)
    portraits = tuple(photo(f"portrait-{n}", taken_at=900 + n, width=2400, height=3600)
                      for n in range(3))
    seed_pool(registry, "library:1", portraits)
    measure(registry, portraits[0], faces=(face(0.0, 0.3, 0.15, 0.5),))
    measure_all(registry, portraits[1:])
    prepare(registry, portraits)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"], starts=1000, media=True)
    plans = [coordinator.delivery(player["player_id"], 1)["plan"] for player in players]
    first = [next(layer for layer in plan.layers if layer.start == 1000) for plan in plans]
    assert first[0].variant != first[1].variant
    by_digest = {f"{n + 1:064x}": item.asset_id for n, item in enumerate(portraits)}
    offsets = {by_digest[layer.variant.sha256]: layer.crop.offset
               for plan in plans for layer in plan.layers}
    assert offsets.get(portraits[0].asset_id, 0.0) == 0.0
    assert all(layer.crop is not None for plan in plans for layer in plan.layers)
    with registry.db.transaction() as conn:
        selected = conn.execute("SELECT assignment_id,asset_id,scene_id,pass_number "
                                "FROM photo_selections ORDER BY starts_at,pass_number").fetchall()
    offered = {layer.assignment_id: by_digest[layer.variant.sha256]
               for plan in plans for layer in plan.layers}
    assert {row["assignment_id"]: row["asset_id"] for row in selected} == offered
    assert {row["scene_id"] for row in selected} == {"scheduled"}
    passes = [row["pass_number"] for row in selected]
    assert passes[0] == 1 and passes == sorted(passes)


def test_an_unfilled_span_is_offered_and_a_change_to_it_alone_is_a_new_plan(registry):
    """A Frame with no photo gets its span on the Plan; a span that changes while the layers and
    the validity stand is still a new revision (the Player would otherwise keep a wrong "nothing
    wanted"). Mutation probe: drop `unfilled` from the unchanged-plan comparison."""
    player = setup_players(registry, 1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], media=True)
    delivered = coordinator.delivery(player["player_id"], 1)["plan"]
    assert delivered.layers == () and delivered.unfilled
    assert delivered.unfilled[0].output_id == "HDMI-A-1"
    coordinator.advance()
    assert coordinator.delivery(player["player_id"], 1)["plan"].revision == delivered.revision
    coordinator.runtime.command("set_scene", Scene(
        scene_id="scheduled", revision=2, loop=True, cycle_seconds=45,
        contributions=(Contribution(target="frame:frame-0", kind="media", source_refs=("library:1",)),)), by="console")
    coordinator.advance()
    revised = coordinator.delivery(player["player_id"], 1)["plan"]
    assert revised.revision > delivered.revision
    assert revised.unfilled != delivered.unfilled and revised.layers == ()


def test_a_report_old_by_centrals_receipt_with_a_loose_clock_still_gets_its_grant(registry):
    """Decision 0032 (B7): freshness is the readiness sequence the Commit echoes, which the Player
    checks; neither the report's age by Central's receipt nor the Player's show-clock bound
    withholds a grant. Mutation probe: restore the receipt-age test."""
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    # A 10-minute turn, so no new layer (and no new revision) comes into the horizon meanwhile.
    coordinator.runtime.command("set_scene", Scene(scene_id="slow", loop=True, cycle_seconds=600,
        contributions=(Contribution(target="frame:frame-0", kind="black"),)), by="console")
    future_program(coordinator, "slow", "slow", 1010, 2000)   # starts at 1020; the clock is 1010
    coordinator.advance()
    plan = coordinator.delivery(player["player_id"], 1)["plan"]
    every = tuple(layer.assignment_id for layer in plan.layers)
    assert coordinator.readiness(player["player_id"], Readiness(
        plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=1,
        secured=every, prepared=every, clock_uncertainty=5.0, capacity_ok=True,
        observed_at=registry.clock.utc(), lost_grants=()))
    assert coordinator.delivery(player["player_id"], 1)["commits"] == ()
    registry.clock.advance(10)                       # 1020: that report is 10 s old
    coordinator.advance()
    assert coordinator.delivery(player["player_id"], 1)["plan"].revision == plan.revision
    [commit] = coordinator.delivery(player["player_id"], 1)["commits"]
    assert commit.readiness_sequence == 1


def test_every_offer_a_player_may_be_cycling_and_its_carried_photo_stay_off_the_other_frame(
        registry):
    """Decision 0032 (B8): Player A reported readiness on revision 1 and was offered revision 2;
    either may be what it cycles if Central goes quiet, so a pass keeps both revisions' listed
    photos, and the photo A reports carrying, off Frame B. Mutation probe: hold only the newest
    offer."""
    players = setup_players(registry, count=2)
    portraits = tuple(photo(f"portrait-{n:02}", taken_at=900 + n, width=2400, height=3600)
                      for n in range(20))
    seed_pool(registry, "library:1", portraits)
    measure_all(registry, portraits)
    prepare(registry, portraits)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"], starts=1000, media=True)
    first = coordinator.delivery(players[0]["player_id"], 1)["plan"]
    assert first.continuations
    offered = {layer.variant.asset_id for player in players
               for layer in coordinator.delivery(player["player_id"], 1)["plan"].layers}
    carried = next(item.asset_id for item in portraits if item.asset_id not in offered)
    assert coordinator.readiness(players[0]["player_id"], Readiness(
        plan_id=first.plan_id, revision=first.revision, authority_epoch=1, sequence=1,
        clock_uncertainty=.01, capacity_ok=True, observed_at=registry.clock.utc(),
        lost_grants=(), carried=(CarriedPhoto(output_id="HDMI-A-1", asset_id=carried),)))
    registry.clock.advance(70)
    coordinator.advance()
    second = coordinator.delivery(players[0]["player_id"], 1)["plan"]
    assert second.revision > first.revision and second.continuations
    # Revision 2 as stored lists one photo fewer than revision 1 (a list changes as the walk
    # moves on; here it is forced, so the two holds differ).
    (continuation,) = second.continuations
    second = second.model_copy(update={"continuations": (continuation.model_copy(
        update={"photos": continuation.photos[1:]}),)})
    with registry.db.transaction() as conn:
        conn.execute("UPDATE plan_offers SET manifest=%s WHERE player_id=%s AND revision=%s",
                     (Jsonb(second.model_dump(mode="json")), players[0]["player_id"],
                      second.revision))

    def listed(plan):
        """Each listed photo and when its hold starts (both Frames' guards before the turn)."""
        layers = {layer.assignment_id: layer for layer in plan.layers}
        return {layers[photo].variant.asset_id: c.start - c.lead - 0.4
                for c in plan.continuations for photo in c.photos}

    only_first = listed(first).keys() - listed(second).keys()
    assert only_first, "revision 1 lists a photo revision 2 does not"
    projection = coordinator.advance().projection
    held = {**listed(second), **listed(first), carried: registry.clock.utc() - 0.4}
    # B may show a listed photo before its hold starts (A shows it before then), never after.
    on_b = [entry for entry in projection.plan
            if entry.frame_id == "frame-1" and entry.asset_id in held
            and entry.end > held[entry.asset_id]]
    assert on_b == []


def _shown_before(coordinator, assets, *, at):
    """The first Frame showed `assets` in the Scene, the first of them last."""
    showings = [PhotoShowing(
        assignment_id=f"before-{at}-{n}", asset_id=asset, frame_id="frame-0", scene_id="scheduled",
        pass_number=1, start=at - n, end=at - n + 1, fade_in=0, after_end="leave_as_is")
        for n, asset in enumerate(assets)]
    with coordinator.db.transaction() as conn:
        coordinator.shown.record_selected_in(conn, showings, by="scheduler")
        for each in showings:
            assert coordinator.shown.record_presented_in(conn, each.assignment_id, each.start, by="node")


def _spare_wall(registry, *, reads=("spare_photos",), frames=2):
    """Frames at half an hour a photo with plenty of portraits, the first Frame having shown three; each
    Player reads `reads`. Answers the coordinator, the Players and the photos shown, newest first."""
    players = setup_players(registry, count=frames)
    for player in players:
        registry.control_hello(player["player_id"], ControlHello(
            authority_epoch=1, schemas=(2,), capabilities=reads))
    portraits = tuple(photo(f"portrait-{n:02}", taken_at=900 + n, width=2400, height=3600)
                      for n in range(40))
    seed_pool(registry, "library:1", portraits)
    measure_all(registry, portraits)
    prepare(registry, portraits)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, [f"frame-{n}" for n in range(frames)], starts=1000, media=True, cycle=1800)
    offered = {layer.variant.asset_id for player in players
               for layer in coordinator.delivery(player["player_id"], 1)["plan"].layers}
    before = [item.asset_id for item in portraits if item.asset_id not in offered][-3:]
    _shown_before(coordinator, before, at=500.0)
    registry.clock.advance(30)
    coordinator.advance()
    return coordinator, players, before


def _spared(plan):
    return [spare.variant.asset_id for each in plan.continuations for spare in each.spares]


def test_a_frame_is_offered_what_it_showed_before_and_no_other_frame_is_given_it(registry):
    """Decision 0055 end to end: the offer lists the Frame's last shown photos, the longest unseen
    first, and while it stands the other Frame is planned none of them (that an offer holds them is
    `held_reservations`' own test, tests/test_wall_plan_continuation.py)."""
    coordinator, players, before = _spare_wall(registry)
    first = coordinator.delivery(players[0]["player_id"], 1)["plan"]
    assert _spared(first) == before[::-1]
    assert _spared(coordinator.delivery(players[1]["player_id"], 1)["plan"]) == []
    projection = coordinator.advance().projection
    starts = min(each.start for each in first.continuations)
    assert not [entry for entry in projection.plan if entry.frame_id == "frame-1"
                and entry.asset_id in before and entry.end > starts]


def test_a_shown_photo_that_cannot_be_read_costs_the_wall_only_its_spares(registry, monkeypatch, caplog):
    """The plan never needed the photos shown before: one bad record, or a failed read, leaves every
    Frame planned. Mutation probe: drop the savepoint of `_spare_source_in` (the pass fails)."""
    coordinator, players, _before = _spare_wall(registry, frames=1)

    def failing(conn, *_args, **_options):
        conn.execute("SELECT 1/0")
    monkeypatch.setattr(coordinator.shown, "last_shown_in", failing)
    advanced = coordinator.advance()
    assert advanced.failures == () and advanced.projection is not None
    assert _spared(coordinator.delivery(players[0]["player_id"], 1)["plan"]) == []
    assert "spare photos left out of the wall: DivisionByZero" in caplog.text


def test_a_spare_allowed_on_one_frame_does_not_stand_on_another():
    """Mutation probe: ask `may_spare` by photo alone in `_continues_alike`."""
    variant = Variant(asset_id="old", recipe_id="e" * 64, sha256="a" * 64, size=20,
                      media_type="image/jpeg", width=30, height=20)
    offered = Continuation(output_id="left", run_id="run", photos=("a",), start=10, seconds=10, spares=(
        SparePhoto(spare_id="spare-1", variant=variant, crop=CENTRED),))
    bare = offered.model_copy(update={"spares": ()})
    for allowed_on, stands in (("left", True), ("right", False)):
        assert _continues_alike((offered,), PlayerProposal(
            player_id="player", layers=(), continuations=(bare,), may_spare={(allowed_on, "old")})) is stands


def test_a_player_that_reads_no_spares_has_none_and_holds_none(registry):
    """Mutation probe: list them for every Player (`_spare_source_in`): the wall keeps photos aside
    that an older Player never shows."""
    coordinator, players, _before = _spare_wall(registry, reads=())
    assert _spared(coordinator.delivery(players[0]["player_id"], 1)["plan"]) == []


def test_other_spares_alone_make_no_new_offer_unless_one_is_no_longer_allowed(registry):
    """A photo an hour long is one offer for the hour: spares that would only come in another order
    change nothing, one the Frame may no longer show leaves at once, and one more is added at once.
    Mutation probes: compare the continuations whole in `_continues_alike`; drop its `may_spare` test;
    drop its count."""
    coordinator, players, before = _spare_wall(registry, frames=1)
    player = players[0]["player_id"]
    first = coordinator.delivery(player, 1)["plan"]
    with registry.db.transaction() as conn:
        conn.execute("UPDATE shown_photos SET starts_at=starts_at-100 WHERE asset_id=%s", (before[0],))
    coordinator.advance()
    assert coordinator.delivery(player, 1)["plan"].revision == first.revision
    with registry.db.transaction() as conn:
        conn.execute("DELETE FROM shown_photos WHERE asset_id=%s", (before[1],))
    coordinator.advance()
    after = coordinator.delivery(player, 1)["plan"]
    assert after.revision > first.revision
    assert _spared(after) == [before[0], before[2]]
    _shown_before(coordinator, [before[1]], at=600.0)
    coordinator.advance()
    assert _spared(coordinator.delivery(player, 1)["plan"]) == [before[0], before[2], before[1]]


def test_a_spare_shown_through_an_outage_is_read_and_records_no_showing(registry):
    """The Player reports the slot it draws; a spare is no selection of Central's, so nothing is written
    and the report is taken. Mutation probe: read a slot's photo from `photos` alone
    (`continuation_source`): the report is refused as unknown."""
    coordinator, players, before = _spare_wall(registry, frames=1)
    plan = coordinator.delivery(players[0]["player_id"], 1)["plan"]
    (continuation,) = plan.continuations
    (drawn,) = continuation_layers(plan, continuation, held={continuation.spares[0].spare_id},
                                   start=continuation.start, end=continuation.start + 0.001)
    assert drawn.variant.asset_id == before[-1]
    coordinator.observe(players[0]["player_id"], Observation(
        plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=1,
        assignment_id=drawn.assignment_id, observed_at=drawn.start + 1, status="presented"))
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM shown_photos").fetchone()["n"] == 3


def test_a_continuation_slot_shown_is_recorded_against_its_source_photo_now_and_after_a_rejoin(
        registry):
    """C3, decision 0032 (E6): a Frame playing its continuation reports each slot under its own
    generated id. Central takes the observation (its show state's mark moves to its number) and
    records the shown history against the source photo; one reported under a revision Central
    has since replaced (a rejoin after an outage) is still refused as stale and still counts as
    shown. Mutation probe: leave `continuation_source` out of `_observed_layer`."""
    player = setup_players(registry, count=1)[0]
    portraits = tuple(photo(f"portrait-{n:02}", taken_at=900 + n, width=2400, height=3600)
                      for n in range(20))
    seed_pool(registry, "library:1", portraits)
    measure_all(registry, portraits)
    prepare(registry, portraits)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000, media=True)

    def slot(plan, k):
        """Slot `k` of the plan's first continuation, the Player holding every listed photo, and
        the listed photo it shows."""
        (continuation, *_) = plan.continuations
        turn = continuation.start + k * continuation.seconds
        (layer, *_) = continuation_layers(plan, continuation, held=continuation.photos,
                                          start=turn, end=turn + 0.001)
        return layer, continuation.photos[k % len(continuation.photos)]

    numbers = itertools.count(1)

    def presented(plan, layer):
        return Observation(plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1,
                           sequence=next(numbers), assignment_id=layer.assignment_id,
                           observed_at=layer.start + 1, status="presented")

    def shown():
        with registry.db.transaction() as conn:
            return {row["assignment_id"] for row in conn.execute(
                "SELECT assignment_id FROM shown_photos").fetchall()}

    first = coordinator.delivery(player["player_id"], 1)["plan"]
    drawn, source = slot(first, 0)
    taken = presented(first, drawn)
    coordinator.observe(player["player_id"], taken)
    with registry.db.transaction() as conn:
        mark = conn.execute("SELECT observed_sequence FROM player_show_state WHERE player_id=%s",
                            (player["player_id"],)).fetchone()["observed_sequence"]
    assert mark == taken.sequence
    assert source in shown() and drawn.assignment_id not in shown()

    registry.clock.advance(70)
    coordinator.advance()
    assert coordinator.delivery(player["player_id"], 1)["plan"].revision > first.revision
    drawn, source = slot(first, 1)
    assert source not in shown()
    with pytest.raises(CoordinationError, match="stale_observation"):
        coordinator.observe(player["player_id"], presented(first, drawn))
    assert source in shown()


def test_a_loose_clock_on_a_later_report_never_ends_a_grant_already_given(registry):
    """Decision 0032 (DESIGN §4, `readiness()`): a Player's show-clock bound is a quality, never a
    reason for Central to drop a Commit; a later report with a 5 s bound keeps the valid
    execution_commits row valid. Mutation probe: invalidate Commits on a report whose bound is
    loose."""
    player = setup_players(registry, count=1)[0]
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", Scene(scene_id="slow", loop=True, cycle_seconds=600,
        contributions=(Contribution(target="frame:frame-0", kind="black"),)), by="console")
    future_program(coordinator, "slow", "slow", 1010, 2000)
    coordinator.advance()
    plan = coordinator.delivery(player["player_id"], 1)["plan"]
    every = tuple(layer.assignment_id for layer in plan.layers)

    def ready(sequence, bound):
        return coordinator.readiness(player["player_id"], Readiness(
            plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=sequence,
            secured=every, prepared=every, clock_uncertainty=bound, capacity_ok=True,
            observed_at=registry.clock.utc(), lost_grants=()))

    assert ready(1, .01)
    registry.clock.advance(10)
    coordinator.advance()
    assert len(coordinator.delivery(player["player_id"], 1)["commits"]) == 1
    ready(2, 5.0)

    def valid():
        with registry.db.transaction() as conn:
            return [row["valid"] for row in conn.execute(
                "SELECT valid FROM execution_commits WHERE player_id=%s",
                (player["player_id"],)).fetchall()]

    assert valid() and all(valid())
    coordinator.advance()
    assert valid() and all(valid())
    # The grant given on report 1 stands; it was never dropped and granted again on report 2.
    [commit] = coordinator.delivery(player["player_id"], 1)["commits"]
    assert commit.readiness_sequence == 1


def test_each_players_reported_bound_reaches_its_frames_guard_grown_while_it_is_silent(
        registry, monkeypatch):
    """Decision 0032 (§2): a Player's reported show-clock bound widens the hand-over guard of its
    own Frames in the pass Central plans, grown by the drift rate for as long as no newer report
    comes (a cut-off Pi free-runs); another Player's Frames keep the limit. Mutation probes: apply
    no reported bound; do not grow it."""
    import central.coordination as coordination
    players = setup_players(registry, count=2)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0", "frame-1"])
    plan = coordinator.delivery(players[0]["player_id"], 1)["plan"]
    assert coordinator.readiness(players[0]["player_id"], Readiness(
        plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=1,
        clock_uncertainty=3.0, capacity_ok=True, observed_at=registry.clock.utc(),
        lost_grants=()))
    seen = []
    real = coordination.project

    def project(*args, **kwargs):
        seen.append(dict(kwargs["frame_uncertainty"]))
        return real(*args, **kwargs)

    monkeypatch.setattr(coordination, "project", project)
    registry.clock.advance(1000)
    coordinator.advance()
    assert seen[-1] == {"frame-0": pytest.approx(3.0 + 100e-6 * 1000)}


def test_an_expired_offer_a_cut_off_player_may_be_cycling_is_kept_until_it_reports_past_it(
        registry):
    """Decision 0032 (§3): Player A reported on revision R and went quiet; Central offered it later
    revisions, and A's offers expired. Every offer at or past R may be what A cycles, so cleanup
    keeps them and their listed photos stay off Player B's Frame; once A reports on a newer
    revision, the older offers no longer hold and go. Mutation probes: delete every expired offer a
    newer one replaces; keep offers older than A's report."""
    players = setup_players(registry, count=2)
    portraits = tuple(photo(f"portrait-{n:02}", taken_at=900 + n, width=2400, height=3600)
                      for n in range(20))
    seed_pool(registry, "library:1", portraits)
    measure_all(registry, portraits)
    prepare(registry, portraits)
    coordinator = Coordinator(registry.db, registry.clock,
                              limits=CoordinationLimits(plan_seconds=600))
    schedule(coordinator, ["frame-0", "frame-1"], starts=1000, media=True)
    a = players[0]["player_id"]
    first = coordinator.delivery(a, 1)["plan"]
    assert first.continuations

    def reported(plan, sequence):
        assert coordinator.readiness(a, Readiness(
            plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=sequence,
            clock_uncertainty=.01, capacity_ok=True, observed_at=registry.clock.utc(),
            lost_grants=()))

    def revisions():
        with registry.db.transaction() as conn:
            return [row["revision"] for row in conn.execute(
                "SELECT revision FROM plan_offers WHERE player_id=%s ORDER BY revision",
                (a,)).fetchall()]

    reported(first, 1)
    registry.clock.advance(70)
    coordinator.advance()
    registry.clock.advance(600)                       # past every offer's validity so far
    projection = coordinator.advance().projection
    assert first.valid_until <= registry.clock.utc()
    assert first.revision in revisions()
    layers = {layer.assignment_id: layer for layer in first.layers}
    held = {layers[photo].variant.asset_id: c.start - c.lead - 0.4
            for c in first.continuations for photo in c.photos}
    assert not [entry for entry in projection.plan if entry.frame_id == "frame-1"
                and entry.asset_id in held and entry.end > held[entry.asset_id]]
    newest = coordinator.delivery(a, 1)["plan"]
    assert newest.revision > first.revision
    reported(newest, 2)
    registry.clock.advance(1)
    coordinator.advance()
    assert revisions() and min(revisions()) >= newest.revision
