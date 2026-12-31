"""A Pi's own show (decision 0063), in the Player's executor: beneath everything of Central's, played from
its queue, and no part of what Central is told."""

from __future__ import annotations

import pytest
from test_executor import Rig, binding, layer, served
from test_executor_resting import Wall, going_on, media, top

from contracts.models import PlayerConfiguration
from contracts.own_show import OwnPhoto, OwnQueue, OwnShows
from contracts.photo_crop import CENTRED
from player.cache import Cache
from player.executor import Executor
from player.own_show import is_own, next_photo
from player.rendering import RecordingRenderer
from player.show_clock import ShowClock
from player.visibility import visible_now

NAMES = ("own1", "own2", "own3")


def queue(*names: str, output: str = "hdmi1", seconds: float = 10, lead: float = 0) -> OwnQueue:
    return OwnQueue(output_id=output, seconds=seconds, lead=lead, photos=tuple(
        OwnPhoto(variant=media(name.encode()), crop=CENTRED) for name in names))


def shows(*queues: OwnQueue, bindings=None, player: str = "player1") -> OwnShows:
    return OwnShows(player_id=player, bindings=(binding(),) if bindings is None else bindings, queues=queues)


class OwnWall(Wall):
    known = (*Wall.known, *(name.encode() for name in NAMES))

    def own(self, *queues: OwnQueue, hold=NAMES, **given) -> None:
        self.executor.accept_own_shows(shows(*queues, **given))
        self.fetch(*hold)

    def fetch(self, *names: str) -> None:
        wanted = {variant.sha256: variant for variant in self.executor.own_wanted()}
        for name in names:
            if (variant := wanted.get(media(name.encode()).sha256)) is not None:
                assert self.executor.acquire_own(variant, [name.encode()], **served(name.encode()))


@pytest.fixture
def wall(tmp_path) -> OwnWall:
    return OwnWall(tmp_path)


def test_it_plays_where_central_has_nothing_in_order_and_round_again(wall):
    """Mutation probe: begin again at the last photo in `next_photo`."""
    wall.own(queue(*NAMES))
    assert wall.go(135) == ["own1", "own2", "own3", "own1"]


def test_central_always_wins_and_the_own_show_takes_over_with_no_gap(wall):
    """Mutation probe: leave the own show's cover out (`above` empty) in `_uncover_own`."""
    wall.own(queue(*NAMES))
    wall.put(top("a", 100, 110), top("b", 110, 120))
    assert wall.go(125) == ["a", "b", "own1"]
    wall.put(top("c", 126, 200), valid_until=200)
    assert wall.go(140) == ["own1", "c"]
    assert not [key for key in wall.executor._assignments if is_own(key)], "covered: it rests"


def test_central_away_with_photos_in_hand_goes_on_with_its_own_show(wall):
    wall.own(queue(*NAMES))
    wall.put(top("a", 100, 110), top("b", 110, 120), continuations=[going_on("a", "b", start=120)])
    assert wall.go(199) == ["a", "b"] * 5


def test_a_central_show_whose_photos_never_came_leaves_the_frame_to_the_own_show(wall):
    """An outage in the middle of a plan's first downloads. Mutation probe: count a layer not held as cover."""
    wall.own(queue(*NAMES))
    wall.put(top("a", 100, 110), top("b", 110, 120), continuations=[going_on("a", "b", start=120)], hold=False)
    assert wall.go(115) == ["own1", "own2"]


def test_a_photo_not_held_is_passed_over(wall):
    wall.own(queue(*NAMES), hold=("own1", "own3"))
    assert wall.go(125) == ["own1", "own3", "own1"]


def test_a_new_list_never_swaps_the_picture_on_screen(wall):
    wall.own(queue("own1", "own2"))
    wall.go(103)
    wall.own(queue("own3", "own2"))
    assert wall.go(119) == ["own1", "own3"]


def test_with_the_show_taken_away_the_frame_keeps_nothing_of_it(wall):
    wall.own(queue(*NAMES))
    wall.go(103)
    wall.executor.accept_own_shows(None)
    assert wall.go(115)[-1] is None


def test_nothing_of_it_reaches_central(wall):
    """No observation, readiness, failure or carried photo. Mutation probe: drop the `is_own` in `_carried`
    or `_report`."""
    wall.put(top("a", 100, 102))
    wall.own(queue(*NAMES), hold=("own1", "own2"))
    wall.go(104)
    said = wall.executor.readiness()
    wall.reports.clear()
    wall.go(125)
    now = wall.executor.readiness()
    assert (now.secured, now.prepared, now.failures, now.carried) == (said.secured, (), (), ())
    assert wall.reports == []
    assert wall.executor.continuing_since(binding()) is None


def test_its_photos_give_way_to_centrals_in_the_cache(tmp_path):
    """Only what is up, or about to be, is pinned."""
    wall = OwnWall(tmp_path)
    wall.own(queue(*NAMES, seconds=100))
    wall.go(103)
    assert wall.cache.stats()["pinned_entries"] == 1


def test_one_photo_is_never_up_on_two_frames():
    own = queue(*NAMES)
    keys = [photo.variant.key for photo in own.photos]
    second = own.photos[1].variant.asset_id
    assert next_photo(own, keys[0], held=keys, elsewhere={second}) == own.photos[2]
    assert next_photo(own, keys[0], held=keys[1:2], elsewhere={second}) is None


# With no Central since the Player started ---------------------------------------------------------------


class Alone(OwnWall):
    """A Player no Central ever answered."""

    def __init__(self, directory) -> None:
        super().__init__(directory)
        self.renderer, self.show_clock = RecordingRenderer(), ShowClock(self.clock.monotonic)
        self.cache = Cache(directory / "alone", 1000)
        self.executor = Executor("player1", self.cache, self.renderer, self.clock, self.show_clock)

    def advance(self, amount: float, *, refresh: bool = False) -> None:
        super().advance(amount, refresh=refresh)


def test_a_player_started_with_central_away_shows_it_on_the_frames_as_last_placed(tmp_path):
    alone = Alone(tmp_path)
    assert alone.tick() is None
    alone.own(queue(*NAMES))
    assert alone.go(125) == ["own1", "own2", "own3"]
    assert alone.reports == []
    assert alone.executor.presented(binding()).since == pytest.approx(alone.clock.monotonic() - 5, abs=.5)


def test_when_central_comes_the_picture_stays_until_centrals_own_is_drawn(tmp_path):
    """Its epoch is new and its time is years from this Pi's. Mutation probes: clear the own turns with the
    epoch's; leave `_follow_clock` out."""
    alone = Alone(tmp_path)
    alone.own(queue(*NAMES))
    alone.go(103)
    sent = alone.clock.monotonic()
    alone.show_clock.sample(server_time=1_800_000_000.0, sent_monotonic=sent, received_monotonic=sent)
    alone.executor.belongs_to("player1")
    alone.executor.accept_configuration(PlayerConfiguration(
        player_id="player1", authority_epoch=7, configuration_revision=4, bindings=(binding(),),
        enabled_outputs=("hdmi1",)))
    drawn = []
    for _ in range(40):
        drawn.append(alone.tick())
        alone.advance(.25)
    assert list(dict.fromkeys(drawn)) == ["own1", "own2"] and None not in drawn
    assert drawn.index("own2") == pytest.approx(28, abs=1), "the turn it was in kept its length"


def test_a_first_layer_of_centrals_that_waits_for_its_grant_covers_it_only_once_it_may_start(tmp_path):
    rig = Rig(tmp_path, bindings=(binding(),))
    rig.executor.accept_own_shows(shows(queue("own1")))
    [wanted] = rig.executor.own_wanted()
    rig.executor.acquire_own(wanted, [b"own1"], **served(b"own1"))
    rig.offer(layer(end=130))
    rig.secure()
    for _ in range(3):
        rig.executor.prepare_imminent()
        rig.executor.tick()
        rig.executor.maintain_cache()
        rig.advance(.25)
    [shown] = visible_now(rig.renderer.outputs["hdmi1"].layers)
    assert is_own(shown.layer.assignment_id)
