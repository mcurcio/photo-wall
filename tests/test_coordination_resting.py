"""A covered show rests (decision 0058), through the real database and Coordinator: what a Player is
offered, what it reports of a resting show, and what Central makes of it."""

from __future__ import annotations

import itertools

import pytest
from support.measured_photos import measure_all
from support.photo_pools import photo, seed_pool
from test_coordination import prepare, setup_players

from central.coordination import CoordinationError, Coordinator, _rests_alike
from central.execution_repository import PostgresExecutionRepository
from central.infra.media_cache_records import _HELD
from central.planner import PlayerProposal
from central.runtime import Contribution, Scene, Transition
from contracts.continuation import resting_layers
from contracts.models import (
    Layer,
    Observation,
    Readiness,
    RestingShow,
    SparePhoto,
    Variant,
    stack_order,
)
from contracts.photo_crop import CENTRED
from contracts.player_control import RESTING_SHOWS, SPARE_PHOTOS, ControlHello


class Wall:
    """One Frame: a Scene of half-hour photos, with one of 30 s photos over it from `cover`. `player`
    reports as a Player does: what it holds, and the topmost layer it shows."""

    def __init__(self, registry, *, reads=(RESTING_SHOWS,)) -> None:
        self.registry = registry
        self.player = setup_players(registry, count=1)[0]["player_id"]
        registry.control_hello(self.player, ControlHello(authority_epoch=1, schemas=(2,), capabilities=reads))
        portraits = tuple(photo(f"portrait-{n:02}", taken_at=900 + n, width=2400, height=3600)
                          for n in range(40))
        seed_pool(registry, "library:1", portraits)
        measure_all(registry, portraits)
        prepare(registry, portraits)
        self.coordinator = Coordinator(registry.db, registry.clock)
        self.numbers = itertools.count(1)
        for scene_id, seconds in (("beneath", 1800), ("over", 30)):
            self.coordinator.runtime.command("set_scene", Scene(
                scene_id=scene_id, loop=True, cycle_seconds=seconds, contributions=(
                    Contribution(target="frame:frame-0", source_refs=("library:1",)),)), by="console")
        self.show("beneath")

    @property
    def now(self) -> float:
        return self.registry.clock.utc()

    @property
    def plan(self):
        return self.coordinator.delivery(self.player, 1)["plan"]

    def show(self, scene_id: str) -> None:
        self.coordinator.runtime.command("activate", scene_id, scene_id, self.now, by="console")
        self.coordinator.advance()

    def runs(self) -> dict[str, str]:
        return {run.scene_id: run.run_id for run in self.coordinator.runtime.read().project(self.now).runs}

    def scenes(self) -> set[str]:
        names = {run: scene for scene, run in self.runs().items()}
        return {names[layer.run_id] for layer in self.plan.layers if layer.end > self.now}

    def ready(self, *also: str) -> None:
        plan = self.plan
        held = tuple(layer.assignment_id for layer in plan.layers if layer.end > self.now) + also
        self.coordinator.readiness(self.player, Readiness(
            plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=next(self.numbers),
            secured=held, prepared=(), clock_uncertainty=.01, capacity_ok=True, observed_at=self.now,
            lost_grants=()))

    def presented(self, assignment_id: str, plan=None) -> None:
        plan = plan or self.plan
        self.coordinator.observe(self.player, Observation(
            plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=next(self.numbers),
            assignment_id=assignment_id, observed_at=self.now, status="presented"))

    def step(self, seconds: float = 30) -> None:
        """What is on screen is reported, all of the plan is held, and Central plans again later."""
        plan = self.plan
        self.ready(*(show.picture.assignment_id for show in plan.resting))
        on = max((layer for layer in plan.layers if layer.start <= self.now < layer.end), key=stack_order)
        self.presented(on.assignment_id)
        self.registry.clock.advance(seconds)
        assert self.coordinator.advance().failures == ()

    def covered(self, by: str = "over") -> None:
        self.step()
        self.show(by)
        for _ in range(3):
            self.step()


def test_a_covered_show_leaves_the_plan_once_its_player_holds_its_next_picture(registry):
    """Mutation probe: leave `rests` out of `_plan`'s call of `project`."""
    wall = Wall(registry)
    wall.step()
    wall.show("over")
    assert wall.scenes() == {"beneath", "over"}
    wall.step()
    assert wall.scenes() == {"beneath", "over"}
    assert [show.run_id for show in wall.plan.resting] == [wall.runs()["beneath"]], "asked for first"
    wall.step()
    assert wall.scenes() == {"over"}
    first = wall.plan.resting[0]
    for _ in range(12):
        wall.step()
        assert wall.scenes() == {"over"}
        assert wall.plan.resting[0].picture == first.picture


def test_an_older_player_is_offered_no_resting_show(registry):
    wall = Wall(registry, reads=())
    wall.covered()
    assert wall.plan.resting == ()
    assert wall.scenes() == {"beneath", "over"}


def test_a_resting_picture_is_kept_and_served_but_never_locked(registry):
    """Its file is pinned for as long as an offer names it, whatever its own times say. Mutation probes:
    drop the `resting` half of `media_authorized_in`, of `_HELD`, or the `a in layers` in `readiness`."""
    wall = Wall(registry)
    wall.covered()
    picture = wall.plan.resting[0].picture
    with registry.db.transaction() as conn:
        config = wall.coordinator._configurations(conn, by="central")[wall.player]
        key = picture.variant.key
        conn.execute("DELETE FROM assignment_locks")
        conn.execute("DELETE FROM plan_offers WHERE revision<%s", (wall.plan.revision,))
        assert PostgresExecutionRepository().media_authorized_in(
            conn, wall.player, 1, config, key, registry.clock.utc() + 1)
        assert key in {row["key"] for row in conn.execute(_HELD).fetchall()}
    wall.ready(picture.assignment_id)
    with registry.db.transaction() as conn:
        assert not [row for row in conn.execute("SELECT assignment_id FROM assignment_locks").fetchall()
                    if row["assignment_id"] == picture.assignment_id]


def test_what_its_player_shows_alone_is_shown_history_and_central_goes_on_with_it(registry):
    """Nothing above can play: the Player uncovers the show itself and says so. Central lays the same
    picture from the instant it began, once. Mutation probe: answer None from `_rest_shown_in`'s
    `resting_slot`."""
    wall = Wall(registry)
    wall.covered()
    plan, (show,) = wall.plan, wall.plan.resting
    at = wall.now + 2
    (alone, _), = resting_layers(show, at, held={show.picture.assignment_id}, start=at, end=at + 5)
    registry.clock.advance(3)
    wall.presented(alone.assignment_id, plan)
    wall.presented(alone.assignment_id, plan)
    with registry.db.transaction() as conn:
        row, = conn.execute("SELECT * FROM shown_photos WHERE assignment_id=%s",
                            (alone.assignment_id,)).fetchall()
    assert (row["asset_id"], row["scene_id"], row["starts_at"]) == (
        show.picture.variant.asset_id, "beneath", at)
    registry.clock.advance(20)
    assert wall.coordinator.advance().failures == ()
    beneath = wall.runs()["beneath"]
    layer = min((each for each in wall.plan.layers if each.run_id == beneath), key=lambda each: each.start)
    assert (layer.start, layer.variant.asset_id) == (at, show.picture.variant.asset_id)


def test_a_spare_its_player_shows_alone_stays_on_the_frame(registry):
    """After a long time alone the Player is past its resting picture, on a photo the Frame had before.
    Mutation probe: leave the shown rows out of what `_plan` hydrates: another photo replaces it."""
    wall = Wall(registry, reads=(RESTING_SHOWS, SPARE_PHOTOS))
    wall.coordinator.runtime.command("set_scene", Scene(      # so slow that it leaves photos over
        scene_id="slow", loop=True, cycle_seconds=600, contributions=(
            Contribution(target="frame:frame-0", source_refs=("library:1",)),)), by="console")
    for _ in range(12):
        wall.step(600)
    wall.covered("slow")
    plan, (show,) = wall.plan, wall.plan.resting
    spare = show.spares[0]
    began = wall.now + 2
    (_, _), (alone, _) = resting_layers(
        show, began - show.seconds, held={show.picture.assignment_id, spare.spare_id},
        start=began - 1, end=began + 5)
    assert (alone.start, alone.variant) == (began, spare.variant)
    registry.clock.advance(3)
    wall.presented(alone.assignment_id, plan)
    registry.clock.advance(20)
    assert wall.coordinator.advance().failures == ()
    beneath = wall.runs()["beneath"]
    layer = min((each for each in wall.plan.layers if each.run_id == beneath), key=lambda each: each.start)
    assert (layer.start, layer.variant.asset_id) == (began, spare.variant.asset_id)


def test_a_known_end_beneath_a_cross_fade_never_leaves_its_player_out(registry):
    """The picture laid for the end is taken back when another show starts over it, and its Run goes on:
    no pass offers it again with another photo, which would leave the Player out of every pass until that
    picture ends. Mutation probe: leave the lead out of `gone` (central/planner_resting.py)."""
    wall = Wall(registry)
    command = wall.coordinator.runtime.command
    command("set_scene", Scene(scene_id="faded", loop=True, cycle_seconds=1800, transition=Transition(seconds=2),
                               contributions=(Contribution(target="frame:frame-0", source_refs=("library:1",)),)),
            by="console")
    command("cancel", wall.runs()["beneath"], wall.now, by="console")
    wall.show("faded")
    start = wall.now
    for _ in range(52):
        wall.step()
    command("activate", "over", "until-the-turn", wall.now, ends_at=start + 1800, by="console")
    wall.coordinator.advance()
    for _ in range(12):
        wall.step()
    command("activate", "over", "again", wall.now, by="console")
    wall.coordinator.advance()
    for _ in range(12):
        wall.step()
        assert not wall.coordinator._left_out_before


def test_a_resting_slot_no_show_of_the_plan_made_is_refused(registry):
    wall = Wall(registry)
    wall.covered()
    with pytest.raises(CoordinationError):
        wall.presented(f"rest-0-{'0' * 16}-{'0' * 32}")


def test_other_spares_alone_make_no_new_offer():
    """The rule of `_continues_alike`, for a resting show. Mutation probes: compare them whole; drop the
    `may_spare` test; drop the count."""
    def show(*spares: str, asset: str = "next") -> RestingShow:
        def variant(name: str) -> Variant:
            return Variant(asset_id=name, recipe_id="e" * 64, sha256="a" * 64, size=20,
                           media_type="image/jpeg", width=30, height=20)
        return RestingShow(
            output_id="left", run_id="run", seconds=10,
            picture=Layer(assignment_id=f"resting-{asset}", run_id="run", output_id="left", frame_id="f",
                          binding_generation=1, start=0, end=10, media_origin=0, variant=variant(asset),
                          crop=CENTRED),
            spares=tuple(SparePhoto(spare_id=f"spare-{name}", variant=variant(name), crop=CENTRED)
                         for name in spares))

    def alike(offered: RestingShow, now: RestingShow, *allowed: str) -> bool:
        return _rests_alike((offered,), PlayerProposal(
            player_id="player", layers=(), resting=(now,), may_spare={("left", each) for each in allowed}))
    assert alike(show("x", "y"), show("y", "z"), "x", "y", "z")
    assert not alike(show("x", "y"), show("y", "z"), "y", "z"), "one is no longer allowed"
    assert not alike(show("x"), show("y", "z"), "x", "y", "z"), "one more is added"
    assert not alike(show(), show(asset="another"))
