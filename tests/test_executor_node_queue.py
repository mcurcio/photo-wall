"""A Node's own queues (decisions 0063 and 0067), in the Player's executor: beneath everything of Central's, played
in their order, and no part of what Central is told."""

from __future__ import annotations

import pytest
from test_executor import Rig, binding, layer, served
from test_executor_resting import Wall, going_on, media, rests, top

from contracts.models import DarkSpan, PhotoCrop, PlayerConfiguration
from contracts.node_queue import FrameQueue, NodeQueues, ReadyItem
from contracts.photo_crop import CENTRED
from player.cache import Cache, CacheCapacityError
from player.executor import Executor
from player.queue_turns import is_own, next_item
from player.rendering import PrepareResult, RecordingRenderer
from player.show_clock import ShowClock
from player.visibility import visible_now

NAMES = ("own1", "own2", "own3")


def item(name: str, seconds: float = 10, **given) -> ReadyItem:
    """An item with its photo's name for an id."""
    return ReadyItem(**{"id": name, "variant": media(name.encode()), "crop": CENTRED, "seconds": seconds, **given})


def queue(*names: str, output: str = "hdmi1", seconds: float = 10, lead: float = 0, up: str | None = None) -> FrameQueue:
    return FrameQueue(output_id=output, lead=lead, up=None if up is None else item(up, seconds),
                      items=tuple(item(name, seconds) for name in names))


def queues(*each: FrameQueue, bindings=None, player: str = "player1") -> NodeQueues:
    return NodeQueues(player_id=player, bindings=(binding(),) if bindings is None else bindings, queues=each)


class OwnWall(Wall):
    known = (*Wall.known, *(name.encode() for name in NAMES))

    def own(self, *each: FrameQueue, hold=NAMES, **given) -> None:
        self.executor.accept_queues(queues(*each, **given))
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
    """Mutation probe: begin again at the last photo in `next_item`."""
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


def test_a_new_list_with_the_picture_on_screen_changes_what_follows_alone(wall):
    wall.own(queue("own1", "own2"))
    wall.go(107)
    wall.own(queue("own1", "own3"))
    assert wall.go(109.5) == ["own1"]
    assert wall.go(119) == ["own1", "own3"]


@pytest.mark.parametrize("names, seconds", [(("own2", "own3"), 3600), (NAMES, 5)])
def test_a_picture_listed_no_more_or_with_a_shorter_turn_ends_once_the_next_is_ready(wall, names, seconds):
    """A photo never to be shown again, and a turn of an hour cut to seconds. Mutation probe: let a turn on
    screen stand in `standing`."""
    wall.own(queue(*NAMES, seconds=3600, lead=2))
    wall.go(103)
    wall.own(queue(*names, seconds=seconds, lead=2))
    seen = wall.go(111)
    assert seen == ["own1", "own2"], "never cut off before the next is prepared"


def test_with_the_show_taken_away_its_picture_goes_and_the_frame_keeps_nothing_of_it(wall):
    """Mutation probe: leave a Frame with no queue out of `_continue`."""
    wall.own(queue(*NAMES, seconds=3600))
    wall.go(103)
    wall.executor.accept_queues(None)
    assert wall.go(112)[-1] is None
    assert not [key for key in wall.executor._assignments if is_own(key)]


def test_black_above_centrals_resting_show_is_above_this_one_too(wall):
    """A Black Scene of Central's. Mutation probe: leave the dark spans out of `_uncover_own`."""
    wall.own(queue(*NAMES))
    wall.put(top("a", 100, 110), resting=[rests(dark=DarkSpan(start=110, until=120))], hold=False)
    wall.hold(wall.plan.layers[0])
    assert wall.go(119) == ["a", None]
    assert wall.go(129)[-1] == "own1"


def test_a_photo_that_cannot_be_drawn_costs_no_turn(wall):
    """The next takes its turn with no gap, and it is asked for no more until the show is stated again.
    Mutation probe: leave `refused` out of `standing`."""
    wall.own(queue(*NAMES))
    failing, prepare = media(b"own2").sha256, wall.renderer.prepare

    def refuses(local, given):
        if local.layer.variant is not None and local.layer.variant.sha256 == failing:
            return PrepareResult("failed", "decode")
        return prepare(local, given)

    wall.renderer.prepare = refuses
    assert wall.go(135) == ["own1", "own3", "own1", "own3"]
    assert wall.executor.own_wanted() == ()


def test_its_photos_take_free_room_alone_and_go_first(tmp_path):
    """Never one of Central's, a spare unpinned included. Mutation probes: evict for a file that yields;
    order what goes by use alone."""
    cache = Cache(tmp_path, 12)
    central, own1, own2, more = (media(data) for data in (b"spare", b"own1", b"own2", b"central"))
    cache.secure(central, [b"spare"], "x", **served(b"spare"))
    cache.release("x")
    cache.secure(own1, [b"own1"], "y", yields=True, **served(b"own1"))
    cache.release("y")
    with pytest.raises(CacheCapacityError):
        cache.secure(own2, [b"own2"], "y", yields=True, **served(b"own2"))
    assert cache.held(central) and cache.held(own1)
    cache.secure(more, [b"central"], "x", **served(b"central"))
    assert cache.held(central) and not cache.held(own1)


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


def test_a_photo_up_on_another_frame_waits_unless_the_frame_would_be_dark():
    own = queue(*NAMES)
    keys = [each.variant.key for each in own.items]
    second = own.items[1].variant.asset_id
    assert next_item(own, "own1", given={"own1"}, held=keys, elsewhere={second}) == own.items[2]
    assert next_item(own, "own1", given={"own1"}, held=keys[1:2], elsewhere={second}) == own.items[1]


@pytest.mark.parametrize("lead", [0, 1])
def test_one_put_first_is_next_but_one_at_the_shortest_turn_too(wall, lead):
    """The turn after this is made as this one begins. Mutation probe: go on from the last turn's place."""
    wall.own(queue("own1", "own2", seconds=5, lead=lead))
    wall.go(102)
    wall.own(queue("own3", "own2", up="own1", seconds=5, lead=lead))
    assert wall.go(106) == ["own1", "own2"]
    wall.own(queue("own3", "own1", up="own2", seconds=5, lead=lead))
    assert wall.go(112)[:2] == ["own2", "own3"]


def test_the_next_ones_time_changed_while_it_is_made_ready_is_kept_to(wall):
    """Mutation probe: only ever shorten a turn in `standing`."""
    wall.own(queue(*NAMES))
    wall.go(108)
    wall.own(FrameQueue(output_id="hdmi1", up=item("own1"), items=(item("own2", 60), item("own3"))))
    assert wall.go(169) == ["own1", "own2"]
    assert wall.go(172) == ["own2", "own3"]


def test_one_made_ready_that_never_began_keeps_its_turn(wall):
    """Central took the Frame in between. Mutation probe: count a turn made as a turn had."""
    wall.own(queue(*NAMES))
    wall.go(107)
    wall.put(top("a", 108, 130), top("b", 130, 140))
    wall.go(139)
    assert wall.go(145) == ["b", "own2"]


# What a queue may ask -----------------------------------------------------------------------------------


def test_each_item_stays_for_its_own_time(wall):
    wall.own(FrameQueue(output_id="hdmi1", items=(item("own1", 5), item("own2", 20), item("own3"))))
    assert wall.go(104) == ["own1"]
    assert wall.go(124) == ["own1", "own2"]
    assert wall.go(127) == ["own2", "own3"]


def test_the_same_photo_queued_twice_is_shown_twice(wall):
    wall.own(FrameQueue(output_id="hdmi1", items=(item("own1"), item("again", variant=media(b"own1")), item("own2"))))
    wall.go(112)
    assert wall.executor._own_last["hdmi1"] == "again"
    assert wall.go(119) == ["own1"] and wall.go(125) == ["own1", "own2"]


def test_what_is_put_first_comes_next(wall):
    wall.own(queue("own1", "own2"))
    wall.go(103)
    wall.own(queue("own3", "own2", up="own1"))
    assert wall.go(125) == ["own1", "own3", "own2"]


@pytest.mark.parametrize("lead", [0, 2])
def test_a_skip_is_seen_as_soon_as_the_next_can_be_drawn(wall, lead):
    """Not a prepare lead later, and never through black. Mutation probe: leave `hastened` out of `_own_turns`."""
    wall.own(queue(*NAMES, seconds=3600, lead=lead))
    wall.go(103)
    wall.own(queue("own2", "own3", seconds=3600, lead=lead))
    seen = wall.go(104 + lead)
    assert seen == ["own1", "own2"]
    assert len(visible_now(wall.renderer.outputs["hdmi1"].layers)) == 1, "the fade is over"
    wall.go(3600)
    assert wall.go(3710)[-1] == "own3", "what follows comes as much sooner"


def test_a_skip_waits_for_a_picture_that_is_still_being_decoded(wall):
    """Mutation probe: bring the next forward whether or not it is prepared."""
    wall.own(queue(*NAMES, seconds=3600))
    wall.go(103)
    prepare = wall.renderer.prepare
    wall.renderer.prepare = lambda local, given: (
        PrepareResult("pending") if local.layer.variant.sha256 == media(b"own2").sha256 and wall.executor._now() < 106
        else prepare(local, given))
    wall.own(queue("own2", "own3", seconds=3600))
    assert wall.go(105.5) == ["own1"]
    seen = wall.go(107)
    assert seen == ["own1", "own2"]


def test_another_queue_on_top_and_the_first_again_from_the_picture_it_was_showing(wall):
    """Show now, and back to normal."""
    wall.own(queue("own2", up="own1", seconds=3600))
    assert wall.go(103) == ["own1"]
    wall.own(queue("own3", seconds=3600))
    assert wall.go(105) == ["own1", "own3"]
    wall.own(queue("own2", up="own1", seconds=3600))
    assert wall.go(107) == ["own3", "own1"]


def test_an_item_cropped_anew_shows_so_from_its_next_turn(wall):
    wall.own(queue(*NAMES))
    wall.go(107)
    moved_crop = PhotoCrop(offset=.1)
    wall.own(FrameQueue(output_id="hdmi1", up=item("own1", crop=moved_crop), items=(item("own2", crop=moved_crop), item("own3"))))
    assert wall.go(109) == ["own1"]
    assert visible_now(wall.renderer.outputs["hdmi1"].layers)[-1].layer.crop == CENTRED
    assert wall.go(115) == ["own1", "own2"]
    assert visible_now(wall.renderer.outputs["hdmi1"].layers)[-1].layer.crop == moved_crop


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
    rig.executor.accept_queues(queues(queue("own1")))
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
