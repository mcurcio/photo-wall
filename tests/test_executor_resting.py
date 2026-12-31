"""A covered show rests (decision 0058), on the Player: its picture is held and unseen while something
above it plays, and shows from the instant nothing above can."""

from __future__ import annotations

import pytest
from test_executor import Rig, binding, served
from test_executor import layer as plain
from test_executor import media as png

from contracts.continuation import REST_PREFIX, resting_id, resting_layers, resting_slot, spare_id
from contracts.models import Continuation, DarkSpan, Layer, RestingShow, SparePhoto, stack_order
from contracts.photo_crop import CENTRED
from player.executor import fetched_layers, may_still_play
from player.stack import uncovered_at
from player.visibility import visible_now


def media(data: bytes):
    """A photo that hides what is beneath it (the executor tests' own is a PNG)."""
    return png(data).model_copy(update={"media_type": "image/jpeg"})


def top(key: str, start: float, end: float, **fields) -> Layer:
    """A picture of the show on top, past its Run's first turn."""
    return plain(key, **{"run_id": "top", "admission_order": 2, "start": start, "end": end,
                         "media_origin": start, "awaits_grant": False,
                         "variant": media(fields.pop("data", key.encode())), **fields})


def rests(data: str = "under", *, run: str = "under", order: int = 1, length: float = 3600, spares=(),
          **fields) -> RestingShow:
    variant = media(data.encode())
    picture = Layer(assignment_id=resting_id("hdmi1", run, variant), run_id=run, output_id="hdmi1",
                    frame_id="frame1", binding_generation=1, start=0, end=length, media_origin=0,
                    variant=variant, crop=CENTRED, admission_order=order)
    return RestingShow(output_id="hdmi1", run_id=run, picture=picture, seconds=length, **{
        "spares": tuple(SparePhoto(spare_id=spare_id("hdmi1", run, media(each.encode())),
                                   variant=media(each.encode()), crop=CENTRED) for each in spares), **fields})


def going_on(*photos: str, start: float, until: float | None = None) -> Continuation:
    return Continuation(output_id="hdmi1", run_id="top", photos=photos, start=start, seconds=10, until=until)


class Wall(Rig):
    """One Frame. `put` offers and holds everything; `go` runs the Player to an instant, a tick each
    quarter second, and answers what it saw on the Frame meanwhile, each once in a row."""

    def __init__(self, directory, **given) -> None:
        super().__init__(directory, bindings=(binding(),), **given)
        self.revision = 0
        self.reports = []

    def put(self, *layers: Layer, resting=(), continuations=(), hold: bool = True, **fields) -> None:
        self.revision += 1
        self.offer(*layers, revision=self.revision, resting=tuple(resting), continuations=tuple(continuations),
                   **{"valid_until": 150, **fields})
        if hold:
            for each in fetched_layers(self.plan):
                if each.variant is not None and each.assignment_id not in self.executor.secured_ids():
                    self.hold(each)

    def hold(self, each: Layer) -> None:
        data = next(data for data in self.known if media(data).sha256 == each.variant.sha256)
        assert self.executor.acquire(each.assignment_id, [data], **served(data))

    known = tuple(name.encode() for name in ("a", "b", "c", "under", "middle", "other", "old"))

    def tick(self) -> str | None:
        self.executor.prepare_imminent()
        self.reports += self.executor.tick()
        self.executor.maintain_cache()
        composition = self.renderer.outputs.get("hdmi1")
        if composition is None or composition.fallback or not composition.layers:
            return None
        seen = visible_now(composition.layers)[-1].layer
        return "black" if seen.variant is None else next(
            data.decode() for data in self.known if media(data).sha256 == seen.variant.sha256)

    def go(self, until: float) -> list[str | None]:
        seen = [self.tick()]
        while self.clock.utc() < until:
            self.advance(0.25)
            if (now := self.tick()) != seen[-1]:
                seen.append(now)
        return seen

    def slots(self) -> list[Layer]:
        return [each.layer for key, each in self.executor._assignments.items() if key.startswith(REST_PREFIX)]


@pytest.fixture
def wall(tmp_path) -> Wall:
    return Wall(tmp_path)


def test_cut_off_the_show_on_top_goes_on_and_the_one_beneath_is_never_seen(wall):
    """The owner's case: after the plan's last short picture the top show repeats, not the hour-long
    photo. Mutation probe: leave `_can_play`'s slots out of what stands above."""
    wall.put(top("a", 100, 110), top("b", 110, 120), resting=[rests()], continuations=[going_on("a", "b", start=120)])
    assert wall.go(199) == ["a", "b"] * 5
    assert wall.slots() == []


def test_at_the_known_end_the_show_beneath_begins_with_no_gap(wall):
    """Mutation probe: answer `now + lead` for the end in `uncovered_at`."""
    wall.put(top("a", 100, 110), top("b", 110, 120), resting=[rests()],
             continuations=[going_on("a", "b", start=120, until=135)])
    assert wall.go(160) == ["a", "b", "a", "b", "under"]
    slot, = wall.slots()
    assert (slot.start, slot.media_origin) == (135, 135), "from its own beginning"


def test_what_it_shows_is_reported_and_read_by_central(wall):
    wall.put(top("a", 100, 110), resting=[rests()])
    assert wall.go(115) == ["a", "under"]
    report, = [each for each in wall.reports if each.assignment_id.startswith(REST_PREFIX)]
    show, slot = resting_slot(wall.plan, report.assignment_id)
    assert (report.status, show, slot) == ("presented", wall.plan.resting[0], wall.slots()[0])


@pytest.mark.parametrize("held", [("picture", "x", "y"), ("x", "y"), ("y",)])
def test_central_reads_when_each_picture_of_a_long_uncovering_began(wall, held):
    """A video of 45 s among photos of 10 s, and not every file held. Mutation probe: count a slot's start
    from the uncovering in `resting_slot`."""
    show = rests(spares=("x", "y"), length=10)
    clip = show.picture.variant.model_copy(update={"media_type": "video/mp4", "duration": 45.0})
    show = show.model_copy(update={"picture": show.picture.model_copy(update={"variant": clip, "end": 45})})
    wall.put(resting=[show], hold=False)
    names = {"picture": show.picture.assignment_id, "x": show.spares[0].spare_id, "y": show.spares[1].spare_id}
    layers = resting_layers(show, 100.5, held={names[each] for each in held}, start=100, end=400)
    assert len(layers) > 9
    for layer, _ in layers:
        _, known = resting_slot(wall.plan, layer.assignment_id)
        assert (known.start, known.end, known.variant) == (layer.start, layer.end, layer.variant)


def test_when_the_picture_above_fails_the_show_beneath_plays_at_once(wall):
    wall.renderer.prepare_failures = {"b"}
    wall.put(top("a", 100, 110), top("b", 110, 120), top("c", 120, 130), resting=[rests()])
    assert wall.go(115) == ["a", "under"]
    assert wall.go(125) == ["under", "c"], "what follows on top is seen again"
    assert wall.executor._uncovered == {} or wall.go(140)[-1] == "under"


def test_a_picture_above_not_on_the_player_covers_nothing_until_it_arrives(wall):
    wall.put(top("a", 100, 110), top("b", 110, 140), resting=[rests()], hold=False)
    wall.hold(wall.plan.layers[0])
    wall.hold(wall.plan.resting[0].picture)
    wall.go(107)
    slot, = wall.slots()
    assert slot.start == 110
    wall.hold(wall.plan.layers[1])
    assert wall.go(130) == ["a", "b"]
    assert wall.slots() == [], "covered in time: it never plays"


def test_a_plan_sent_again_swaps_no_picture_that_plays(wall):
    """Mutation probe: drop `_still_uncovered`: the slot is superseded and another photo begins."""
    wall.put(top("a", 100, 110), resting=[rests()])
    wall.go(115)
    before = wall.slots()
    wall.put(resting=[rests("other")])
    assert wall.go(125) == ["under"]
    assert wall.slots() == before
    owner = f"pwexec:player1:1:{before[0].assignment_id}"
    assert owner in wall.executor._pin_intents, "its file has a pin of its own"


def test_central_takes_over_with_the_same_picture_and_nothing_else_is_seen(wall):
    """Central lays the picture from the instant the Player uncovered it."""
    wall.put(top("a", 100, 110), resting=[rests()])
    wall.go(115)
    wall.put(top("mine", 110, 170, run_id="under", admission_order=1, data=b"under"), valid_until=200)
    assert wall.go(160) == ["under"]
    assert wall.slots() == []


def test_covered_again_it_stops_once_the_one_above_is_seen(wall):
    wall.put(top("a", 100, 110), resting=[rests()])
    wall.go(115)
    wall.put(top("b", 116, 150, fade_in=2), resting=[rests()])
    assert wall.go(116.5)[0] == "under"
    assert wall.slots(), "still seen beneath the fade-in"
    assert wall.go(125)[-1] == "b"
    assert wall.slots() == []


def test_under_black_the_frame_stays_dark_without_central(wall):
    """Mutation probe: leave `show.dark` out of `_uncover`."""
    night = top("night", 100, 120, presentation="black", variant=None)
    dark = DarkSpan(start=100, until=140)
    wall.put(night, resting=[rests(dark=dark)], valid_until=120)
    seen = wall.go(139)
    assert "under" not in seen
    assert wall.go(145)[-1] == "under"


def test_through_a_png_the_show_beneath_is_not_covered(wall):
    clear = top("b", 100, 140)
    clear = clear.model_copy(update={"variant": clear.variant.model_copy(update={"media_type": "image/png"})})
    wall.put(clear, resting=[rests()])
    wall.go(105)
    assert wall.slots()


def test_of_two_that_rest_the_upper_one_plays_and_the_lower_when_it_ends(wall):
    wall.put(top("a", 100, 110, admission_order=3),
             resting=[rests(), rests("middle", run="middle", order=2, until=125)])
    wall.go(105)
    assert [slot.run_id for slot in wall.slots()] == ["middle"], "the lower one is still covered"
    assert wall.go(140) == ["a", "middle", "under"]


def test_its_run_over_it_plays_no_more(wall):
    wall.put(top("a", 100, 110), resting=[rests(until=130)])
    assert wall.go(135) == ["a", "under", None]
    picture = wall.plan.resting[0].picture
    assert may_still_play(wall.plan, picture, 129) and not may_still_play(wall.plan, picture, 130)


def test_uncovered_for_longer_than_its_picture_it_goes_round_its_spares(wall):
    old = media(b"old")
    wall.executor.cache.secure(old, [b"old"], "someone", **served(b"old"))
    wall.put(top("a", 100, 110), resting=[rests(length=10, spares=["old"])])
    assert wall.go(145)[:4] == ["a", "under", "old", "under"]


def test_a_resting_picture_is_held_while_it_is_not_seen_and_never_prepared(wall):
    """However long: its times count from its uncovering, so they are never this instant's."""
    wall.put(top("a", 100, 149), resting=[rests(length=20)])
    wall.go(145)
    picture = wall.plan.resting[0].picture
    assert picture.assignment_id in wall.executor.readiness().secured
    assert picture.assignment_id not in {each.layer.assignment_id for each in wall.renderer.preparations}
    assert wall.executor.cache.path_for(picture.variant) is not None


def test_a_resting_picture_that_cannot_be_fetched_is_told_to_central(wall):
    wall.put(top("a", 100, 110), resting=[rests()], hold=False)

    def broken():
        yield b"un"
        raise OSError("gone")
    key = wall.plan.resting[0].picture.assignment_id
    assert not wall.executor.acquire(key, broken(), **served(b"under"))
    assert [(each.assignment_id, each.code) for each in wall.executor.failures] == [(key, "download")]


@pytest.mark.parametrize(("covers", "since", "hidden", "at"), [
    ([(90, 200, 0)], None, True, None),            # covered past the lead
    ([(90, 103, 2)], None, True, 101),             # it begins as the last one fades out
    ([(90, 103, 0), (103, 300, 0)], None, True, None),
    ([(90, 103, 0), (104, 300, 0)], None, True, 103),
    ([], None, False, 100),                        # nothing above
    ([(90, 300, 0)], 97, False, 97),               # what covers it is not seen yet
    ([(90, 300, 0)], 97, True, None),
    ([(90, 103, 0)], 97, True, 97),                # what covers it is gone in a moment
])
def test_when_a_resting_show_plays(covers, since, hidden, at):
    assert uncovered_at(covers, now=100, lead=5, since=since, hidden=hidden) == at


def test_the_resting_shows_are_ordered_by_their_pictures():
    assert stack_order(rests().picture)[:3] < stack_order(top("a", 0, 1))[:3]
