"""Each Frame's continuation lists and what an offer holds (decision 0032,
central/wall_plan/continuation.py): never a photo another Frame uses, past the plan's layers.

Owner, 2026-10-11: "Never show the same photo on two frames at the same time"; 2026-11-15 (Q1,
guidance): a Frame cut off from Central cycles "its own next photos", "never a photo another Frame
is using"."""

import pytest
from support.key_content_builders import measured
from support.position import LIGHTING

from central.wall_plan.continuation import (
    ContinuationSegment,
    FrameExtent,
    ListedPhoto,
    continuation_lists,
    held_reservations,
)
from central.wall_plan.spares import SPARE_PHOTOS, SpareCandidate, enough_fitting, spare_allowance
from contracts.models import Continuation, Layer, OutputBinding, Plan, Variant
from contracts.on_screen import Extent
from contracts.photo_crop import CENTRED


def segment(frame, photos, *, start=100.0, until=None, player="player", run="run", lead=0.0):
    return ContinuationSegment(
        player_id=player, frame_id=frame, output_id=f"out-{frame}", run_id=run, start=start,
        seconds=10, lead=lead, fade_in=0, fade_out=0, until=until,
        candidates=tuple(ListedPhoto(assignment_id=f"{frame}-{photo}", asset_id=photo)
                         for photo in photos))


def listed(lists, player="player"):
    return {c.output_id: c.photos for c in lists.get(player, ())}


def test_the_lists_of_one_pass_never_share_a_photo():
    """B4: the earlier segment keeps a photo both Frames' offered windows hold. Mutation probe:
    skip the earlier-segment exclusion (both lists name "shared")."""
    lists = continuation_lists(
        [segment("left", ("shared", "a")), segment("right", ("shared", "b"), start=101)],
        extents={}, guard={}).players
    assert listed(lists) == {"out-left": ("left-shared", "left-a"), "out-right": ("right-b",)}


def test_a_photo_on_another_frame_over_the_span_is_left_out_and_one_before_it_is_not():
    extents = {
        "a": [FrameExtent(frame_id="right", extent=Extent(start=90, end=105))],
        "b": [FrameExtent(frame_id="right", extent=Extent(start=0, end=99.5))],
        "c": [FrameExtent(frame_id="left", extent=Extent(start=0))],     # its own Frame
    }
    lists = continuation_lists([segment("left", ("a", "b", "c"))], extents=extents,
                               guard={"left": 1.0}).players
    # The guard widens the span to [99, ...): "b" ends at 99.5 on another Frame, so it is out too.
    assert listed(lists) == {"out-left": ("left-c",)}
    lists = continuation_lists([segment("left", ("a", "b", "c"))], extents=extents, guard={}).players
    assert listed(lists) == {"out-left": ("left-b", "left-c")}


def test_a_segment_with_no_photo_left_gives_no_continuation_and_carries_its_pace():
    extents = {"a": [FrameExtent(frame_id="right", extent=Extent(start=0))]}
    assert continuation_lists([segment("left", ("a",))], extents=extents, guard={}).players == {}
    lists = continuation_lists([segment("left", ("b",), until=150, lead=2)], extents={}, guard={}).players
    assert lists == {"player": (Continuation(output_id="out-left", run_id="run",
                                             photos=("left-b",), start=100, seconds=10, lead=2,
                                             until=150),)}


def test_two_segments_on_one_output_in_turn_are_accepted_and_overlapping_ones_refused():
    first = segment("left", ("a",), until=130, run="show")
    second = segment("left", ("b",), start=130, run="default")
    assert len(continuation_lists([first, second], extents={}, guard={}).players["player"]) == 2
    with pytest.raises(ValueError, match="segments overlap"):
        continuation_lists([first, segment("left", ("b",), start=131, lead=2, run="default")],
                           extents={}, guard={}).players
    with pytest.raises(ValueError, match="segments overlap"):
        continuation_lists([segment("left", ("a",)), segment("left", ("b",), start=200)],
                           extents={}, guard={}).players


def test_an_offer_holds_each_listed_photo_on_its_frame_to_until_with_the_guard():
    still = Variant(asset_id="photo-a", recipe_id="e" * 64, sha256="a" * 64, size=20,
                    media_type="image/jpeg", width=30, height=20)
    layer = Layer(assignment_id="a", run_id="run", output_id="hdmi1", frame_id="frame1",
                  binding_generation=1, start=0, end=10, media_origin=0, variant=still,
                  crop=CENTRED)
    binding = OutputBinding(output_id="hdmi1", frame_id="frame1", generation=1,
                            lighting=LIGHTING, display_mm=None)
    common = dict(plan_id="plan", revision=1, player_id="player", authority_epoch=1, issued_at=0,
                  valid_from=0, valid_until=60, bindings=(binding,), layers=(layer,))
    open_ended = Plan(**common, continuations=(Continuation(
        output_id="hdmi1", run_id="run", photos=("a",), start=10, seconds=10, lead=1),))
    held = held_reservations(open_ended, guard=0.5)
    assert [(r.frame_id, r.asset_id, r.extent) for r in held] == [
        ("frame1", "photo-a", Extent(start=8.5))]
    ending = Plan(**common, continuations=(Continuation(
        output_id="hdmi1", run_id="run", photos=("a",), start=10, seconds=10, until=40),))
    assert held_reservations(ending, guard=0.5)[0].extent == Extent(start=9.5, end=40.5)
    assert held_reservations(Plan(**common), guard=0.5) == ()


def test_a_photo_its_layer_keeps_after_its_end_is_held_and_listed_open_ended():
    """Decision 0032 with contracts/on_screen.py's kept still: a listed photo whose layer keeps it
    after its end ("keep_this_photo") may stay on its Frame past `until`, until something replaces
    it, so its hold and its list span are open-ended; another Frame's later segment never lists it.
    Mutation probe: end a kept photo's hold at `until`."""
    still = Variant(asset_id="photo-a", recipe_id="e" * 64, sha256="a" * 64, size=20,
                    media_type="image/jpeg", width=30, height=20)
    layer = Layer(assignment_id="a", run_id="run", output_id="hdmi1", frame_id="frame1",
                  binding_generation=1, start=0, end=10, media_origin=0, variant=still,
                  crop=CENTRED, after_end="keep_this_photo")
    binding = OutputBinding(output_id="hdmi1", frame_id="frame1", generation=1,
                            lighting=LIGHTING, display_mm=None)
    plan = Plan(plan_id="plan", revision=1, player_id="player", authority_epoch=1, issued_at=0,
                valid_from=0, valid_until=60, bindings=(binding,), layers=(layer,),
                continuations=(Continuation(output_id="hdmi1", run_id="run", photos=("a",),
                                            start=10, seconds=10, until=40),))
    assert held_reservations(plan, guard=0.5)[0].extent == Extent(start=9.5)

    kept = segment("left", (), until=130)
    kept = kept.model_copy(update={"candidates": (
        ListedPhoto(assignment_id="left-a", asset_id="a", kept=True),)})
    later = segment("right", ("a",), start=200, until=260)
    assert listed(continuation_lists([kept, later], extents={}, guard={}).players) == {
        "out-left": ("left-a",)}
    # Not kept, the photo is free on the right once the left's segment has ended.
    plain = segment("left", ("a",), until=130)
    assert listed(continuation_lists([plain, later], extents={}, guard={}).players) == {
        "out-left": ("left-a",), "out-right": ("right-a",)}


def with_spares(frame, photos, shown, limit, *, after_end="leave_as_is", **fields):
    return segment(frame, photos, **fields).model_copy(update={"spare_limit": limit, "spares": tuple(
        SpareCandidate(crop=CENTRED, after_end=after_end, candidate=measured(
            name, 1080, 1920, variant=Variant(
                asset_id=name, recipe_id="e" * 64, sha256="a" * 64, size=20, media_type="image/jpeg",
                width=1080, height=1920))) for name in shown)})


def spares_of(lists):
    return {c.output_id: [spare.variant.asset_id for spare in c.spares]
            for each in lists.values() for c in each}


def test_spares_are_listed_the_longest_unseen_first_within_the_frames_limit():
    """Decision 0056: the last shown are taken, the longest unseen of them plays first."""
    lists = continuation_lists([with_spares("left", ("a",), ("newest", "newer", "older", "oldest"), 3)],
                               extents={}, guard={}).players
    assert spares_of(lists) == {"out-left": ["older", "newer", "newest"]}


def test_a_spare_never_takes_a_photo_a_list_a_slot_or_another_frames_spare_has():
    """"Never show the same photo on two frames at the same time": every list is made before a spare is
    given, and the Frames take spares in turn. Mutation probe: give each segment its spares as its
    list is made ("right" loses "b")."""
    extents = {"busy": [FrameExtent(frame_id="other", extent=Extent(start=90, end=200))]}
    lists = continuation_lists([
        with_spares("left", ("a",), ("a", "b", "busy", "both", "x", "y"), 2),
        with_spares("right", ("b",), ("both", "z", "x"), 2, start=101)], extents=extents, guard={}).players
    assert listed(lists) == {"out-left": ("left-a",), "out-right": ("right-b",)}
    assert spares_of(lists) == {"out-left": ["x", "both"], "out-right": ["z"]}


def test_a_frames_shows_share_its_limit():
    """A Show and the Scene it covers are two continuations of one Frame: its limit is for both."""
    lists = continuation_lists([
        with_spares("left", ("a",), ("x", "y", "z"), 2, until=150),
        with_spares("left", ("b",), ("u", "v", "w"), 2, start=150)], extents={}, guard={}).players
    assert sum(len(each.spares) for each in lists["player"]) == 2


def test_a_spare_its_frame_keeps_after_the_end_is_held_with_the_lists():
    """What an offer holds covers its spares: no other Frame is given one while it stands. Mutation
    probe: reserve the listed photos alone (`held_reservations`)."""
    lists = continuation_lists([with_spares("frame1", ("a",), ("old",), 1, until=150,
                                            after_end="keep_this_photo")], extents={}, guard={}).players
    binding = OutputBinding(output_id="out-frame1", frame_id="frame1", generation=1, lighting=LIGHTING,
                            display_mm=None)
    layer = Layer(assignment_id="frame1-a", run_id="run", output_id="out-frame1", frame_id="frame1",
                  binding_generation=1, start=90, end=100, media_origin=90, crop=CENTRED,
                  variant=Variant(asset_id="a", recipe_id="e" * 64, sha256="a" * 64, size=20,
                                  media_type="image/jpeg", width=30, height=20))
    plan = Plan(plan_id="plan", revision=1, player_id="player", authority_epoch=1, issued_at=0,
                valid_from=0, valid_until=100, bindings=(binding,), layers=(layer,),
                continuations=lists["player"])
    held = {each.asset_id: each.extent for each in held_reservations(plan, guard=1.0)}
    assert held["old"].start == held["a"].start and held["old"].end is None and held["a"].end is not None


@pytest.mark.parametrize(("fitting", "planned", "frames", "allowed"), [
    (40, 20, 1, 5),         # a quarter of the 20 left over
    (40, 20, 2, 2),         # split between the Frames of the pool
    (20, 20, 1, 0),         # the wall needs them all
    (10, 40, 1, 0),
    (5000, 20, 3, SPARE_PHOTOS)])
def test_spares_come_only_from_what_the_wall_leaves_over(fitting, planned, frames, allowed):
    assert spare_allowance(fitting, planned, frames) == allowed
    assert spare_allowance(min(fitting, enough_fitting(planned, frames)), planned, frames) == allowed
