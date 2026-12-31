"""A covered show rests (decision 0058), from Central's Planner to the screen: short videos over a
background show of hour-long photos, the case the owner saw. No physical rendering claim."""

from __future__ import annotations

from support.position import LIGHTING
from test_executor import served
from test_planner_resting import CLIPS, PHOTOS, House

from contracts.models import OutputBinding, Plan, PlayerConfiguration
from contracts.time import ManualClock
from player.cache import Cache
from player.executor import Executor, fetched_layers
from player.rendering import RecordingRenderer
from player.show_clock import ShowClock
from player.visibility import visible_now

OVER = {clip.asset_id for clip in CLIPS}
UNDER = {each.asset_id for each in PHOTOS}


class Theatre:
    """Central's Planner (`House`) and a Player that takes each plan it makes, while they are connected."""

    def __init__(self, directory, **given) -> None:
        self.house = House(**given)
        self.clock = ManualClock(0)
        self.show_clock = ShowClock(self.clock.monotonic)
        self.sync()
        self.renderer = RecordingRenderer(8)
        self.executor = Executor("player", Cache(directory / "cache", 1 << 20), self.renderer, self.clock,
                                 self.show_clock)
        self.bindings = (OutputBinding(output_id="out-a", frame_id="a", generation=1, lighting=LIGHTING,
                                       display_mm=None),)
        self.executor.accept_configuration(PlayerConfiguration(
            player_id="player", authority_epoch=1, configuration_revision=1, bindings=self.bindings,
            enabled_outputs=("out-a",)))
        self.revision, self.offered, self.connected = 0, None, True

    def sync(self) -> None:
        now = self.clock.monotonic()
        self.show_clock.sample(server_time=self.clock.utc(), sent_monotonic=now, received_monotonic=now)

    def plan(self) -> None:
        now = self.clock.utc()
        result = self.house.at(now)
        made = result.for_player("player")
        # Every layer starts by its own time: grants are Coordination's, not this test's.
        layers = tuple(layer.model_copy(update={"awaits_grant": False}) for layer in made.layers)
        offered = (layers, made.continuations, made.resting)
        if offered == self.offered:
            return
        self.offered, self.revision = offered, self.revision + 1
        plan = Plan(plan_id="plan", revision=self.revision, player_id="player", authority_epoch=1, issued_at=now,
                    valid_from=now, valid_until=result.valid_until, bindings=self.bindings, layers=layers,
                    continuations=made.continuations, resting=made.resting)
        self.executor.accept_plan(plan)
        for each in fetched_layers(plan):
            if each.variant is not None and each.assignment_id not in self.executor.secured_ids():
                data = each.variant.asset_id.encode()
                assert self.executor.acquire(each.assignment_id, [data], **served(data))

    def go(self, until: float) -> list[tuple[float, str | None]]:
        """The photo or video seen, each time another one is, a look every half second."""
        seen: list[tuple[float, str | None]] = []
        while (now := self.clock.utc()) < until:
            if self.connected and now % 30 == 0:
                self.plan()
            self.executor.prepare_imminent()
            self.executor.tick()
            drawn = self.renderer.outputs.get("out-a")
            top = None if drawn is None or drawn.fallback or not drawn.layers else (
                visible_now(drawn.layers)[-1].layer.variant.asset_id)
            if not seen or seen[-1][1] != top:
                seen.append((now, top))
            self.clock.advance(0.5)
            self.sync()
        return seen


def test_short_videos_over_hour_long_photos_from_central_to_the_screen(tmp_path):
    """While Central is there, through two hours without it, and at the end of the show on top."""
    theatre = Theatre(tmp_path)
    assert {asset for _, asset in theatre.go(120)} == {"p00"}
    theatre.house.instance.activate("over", "o", 120, ends_at=9000)
    with_central = theatre.go(1500)
    assert {asset for _, asset in with_central} <= OVER, "never the hour-long photo, never black"
    theatre.connected = False
    alone = theatre.go(8990)
    assert {asset for _, asset in alone} <= OVER
    after = theatre.go(9600)
    beneath = [(now, asset) for now, asset in after if asset not in OVER]
    assert len(beneath) == 1 and abs(beneath[0][0] - 9000) <= 60 and beneath[0][1] == "p01", (
        "then the show beneath goes on with its next photo, and keeps it")
    assert beneath[0][0] == max(now for now, _ in after)
