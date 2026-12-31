"""The one generator of a continuation's slots (decision 0032, contracts/continuation.py): what a
Frame shows past its plan's layers, read alike by Central and the Player."""

import pytest
from support.position import LIGHTING

from contracts.continuation import (
    CONTINUATION_PREFIX,
    continuation_assignment_id,
    continuation_layers,
    continuation_source,
    spare_id,
)
from contracts.models import Continuation, Layer, OutputBinding, Plan, SparePhoto, Variant
from contracts.photo_crop import CENTRED


def _layer(assignment_id, start, end):
    still = Variant(asset_id=f"asset-{assignment_id}", recipe_id="e" * 64, sha256="a" * 64,
                    size=20, media_type="image/jpeg", width=30, height=20)
    return Layer(assignment_id=assignment_id, run_id="run", output_id="hdmi1", frame_id="frame1",
                 binding_generation=1, start=start, end=end, media_origin=start, variant=still,
                 crop=CENTRED, fade_in=1, fade_out=1, after_end="keep_this_photo",
                 awaits_grant=assignment_id == "a")


def _plan(**fields):
    continuation = Continuation(**{"output_id": "hdmi1", "run_id": "run", "photos": ("a", "b", "c"),
                                   "start": 30, "seconds": 10, "lead": 1, "fade_in": 1,
                                   "fade_out": 1, **fields})
    binding = OutputBinding(output_id="hdmi1", frame_id="frame1", generation=1, lighting=LIGHTING,
                            display_mm=None)
    plan = Plan(plan_id="plan", revision=1, player_id="player", authority_epoch=1, issued_at=0,
                valid_from=0, valid_until=60, bindings=(binding,),
                layers=(_layer("a", 0, 11), _layer("b", 10, 21), _layer("c", 20, 30)),
                continuations=(continuation,))
    return plan, continuation


def test_each_slot_is_a_turn_less_its_lead_cycling_the_listed_photos():
    """B2: slot k runs [start + k*seconds - lead, start + (k+1)*seconds) and shows the k-th photo,
    cycling, with its source's variant and crop and no grant."""
    plan, continuation = _plan()
    layers = continuation_layers(plan, continuation, held={"a", "b", "c"}, start=30, end=70)
    assert [(layer.start, layer.end) for layer in layers] == [
        (29, 40), (39, 50), (49, 60), (59, 70), (69, 80)]
    assert [layer.variant.asset_id for layer in layers] == [
        "asset-a", "asset-b", "asset-c", "asset-a", "asset-b"]
    assert all(layer.media_origin == layer.start and not layer.awaits_grant for layer in layers)
    assert all((layer.fade_in, layer.fade_out) == (1, 1) for layer in layers)
    assert all(layer.after_end == "keep_this_photo" and layer.crop == CENTRED for layer in layers)
    assert all(layer.assignment_id.startswith(CONTINUATION_PREFIX) for layer in layers)


def test_a_continuation_that_keeps_its_steps_gives_each_photo_its_layers_length():
    """Decision 0054, One video leads: Frames holding the same steps repeat them together. Mutation
    probe: drop the `keeps_steps` branch of contracts/continuation.py `_turn_seconds`."""
    plan, continuation = _plan(keeps_steps=True)
    long = plan.layers[1].model_copy(update={"end": 41})      # its turn: 11 to 41, a 30 s step
    plan = plan.model_copy(update={"layers": (plan.layers[0], long, plan.layers[2])})
    layers = continuation_layers(plan, continuation, held={"a", "b", "c"}, start=30, end=90)
    assert [(layer.start, layer.end) for layer in layers] == [(29, 40), (39, 70), (69, 79), (78, 89), (88, 119)]


def test_a_photo_not_held_is_skipped_and_none_held_gives_nothing():
    plan, continuation = _plan()
    layers = continuation_layers(plan, continuation, held={"a", "c"}, start=30, end=60)
    assert [layer.variant.asset_id for layer in layers] == ["asset-a", "asset-c", "asset-a", "asset-c"]
    assert continuation_layers(plan, continuation, held=set(), start=30, end=60) == ()


def test_until_cuts_the_last_slot_and_its_fades_and_no_slot_starts_at_or_past_it():
    plan, continuation = _plan(until=50.5, fade_in=1, fade_out=1)
    layers = continuation_layers(plan, continuation, held={"a", "b", "c"}, start=0, end=200)
    assert [(layer.start, layer.end) for layer in layers] == [(29, 40), (39, 50), (49, 50.5)]
    assert (layers[-1].fade_in, layers[-1].fade_out) == (1, 0.5)
    short_plan, short = _plan(until=49.5)
    last = continuation_layers(short_plan, short, held={"a"}, start=0, end=200)[-1]
    assert (last.start, last.end, last.fade_in, last.fade_out) == (49, 49.5, 0, 0.5)


def test_slot_ids_are_stable_and_name_their_source():
    """The executor's passes and Central's observation reading name one slot alike."""
    plan, continuation = _plan()
    early = continuation_layers(plan, continuation, held={"a", "b", "c"}, start=30, end=45)
    late = continuation_layers(plan, continuation, held={"a", "b", "c"}, start=40, end=60)
    assert early[1].assignment_id == late[0].assignment_id
    assert early[1].assignment_id == continuation_assignment_id(continuation, 1, "b")
    assert continuation_source(plan, early[1].assignment_id, at=45) == (continuation, 1, plan.layers[1])
    assert continuation_source(plan, "b", at=45) is None
    assert continuation_source(plan, early[1].assignment_id, at=200) is None


def test_the_generator_refuses_a_foreign_continuation_an_empty_window_and_a_negative_slot():
    plan, continuation = _plan()
    _, other = _plan(start=31)
    with pytest.raises(ValueError, match="continuation not in plan"):
        continuation_layers(plan, other, held={"a"}, start=0, end=10)
    with pytest.raises(ValueError, match="empty window"):
        continuation_layers(plan, continuation, held={"a"}, start=10, end=10)
    with pytest.raises(ValueError, match="negative slot"):
        continuation_assignment_id(continuation, -1, "a")


def _with_video(duration, **fields):
    plan, _ = _plan(**fields)
    clip = Variant(asset_id="asset-b", recipe_id="e" * 64, sha256="a" * 64, size=20, media_type="video/mp4",
                   width=30, height=20, duration=duration)
    layers = tuple(Layer(**{**layer.model_dump(), "variant": clip, "after_end": "leave_as_is"})
                   if layer.assignment_id == "b" else layer for layer in plan.layers)
    plan = plan.model_copy(update={"layers": layers})
    return plan, plan.continuations[0]


def test_a_video_slot_lasts_the_video_and_the_next_starts_its_lead_before_the_end():
    """Decision 0043, cut off from Central too."""
    plan, continuation = _with_video(25)
    held = {"a", "b", "c"}
    layers = continuation_layers(plan, continuation, held=held, start=30, end=100)
    assert [(layer.start, layer.end) for layer in layers] == [
        (29, 40), (39, 64), (63, 74), (73, 84), (83, 108)]
    late = continuation_layers(plan, continuation, held=held, start=10_000, end=10_050)
    assert all(earlier.end - 1 == later.start for earlier, later in zip(late, late[1:]))
    assert late[0].start <= 10_000 < late[0].end
    # Central names each slot without knowing what the Player held.
    for some in (held, {"b"}, {"a", "b"}):
        for layer in continuation_layers(plan, continuation, held=some, start=10_000, end=10_050):
            found = continuation_source(plan, layer.assignment_id, at=layer.start + 1)
            assert found is not None and found[2].variant == layer.variant


def test_a_video_shorter_than_its_two_fades_holds_its_last_frame():
    plan, continuation = _with_video(1.5)
    layers = continuation_layers(plan, continuation, held={"b"}, start=30, end=33)
    assert [(layer.start, layer.end) for layer in layers] == [(29, 31), (30, 32), (31, 33), (32, 34)]
    assert layers[0].position(31) == 1.5


def _spare(asset, **fields):
    variant = Variant(asset_id=asset, recipe_id="e" * 64, sha256="b" * 64, size=20,
                      media_type="image/jpeg", width=30, height=20)
    return SparePhoto(**{"spare_id": spare_id("hdmi1", "run", variant), "variant": variant,
                         "crop": CENTRED, **fields})


def test_a_round_shows_the_spares_first_then_the_plans_own_photos():
    """Decision 0055: past the plan the first picture is one not seen lately, never the one just shown;
    a spare the Player no longer holds is passed over. Mutation probe: list the spares last."""
    old, older = _spare("old"), _spare("older", after_end="leave_as_is")
    plan, continuation = _plan(spares=(older, old))
    every = {"a", "b", "c", older.spare_id, old.spare_id}
    layers = continuation_layers(plan, continuation, held=every, start=30, end=90)
    assert [layer.variant.asset_id for layer in layers] == [
        "older", "old", "asset-a", "asset-b", "asset-c", "older", "old"]
    assert [layer.after_end for layer in layers[:2]] == ["leave_as_is", "leave_as_is"]
    assert all(layer.end - layer.start == 11 and layer.fade_in == 1 and not layer.awaits_grant
               for layer in layers)
    without = continuation_layers(plan, continuation, held=every - {older.spare_id}, start=30, end=50)
    assert [layer.variant.asset_id for layer in without] == ["old", "asset-a", "asset-b"]


def test_a_slot_of_a_spare_names_it_and_a_spare_keeps_its_id_across_plans():
    """Central reads a slot's photo off the plan; the Player keeps what it holds of a spare from plan
    to plan by its id."""
    spare = _spare("old")
    plan, continuation = _plan(spares=(spare,))
    slot = continuation_layers(plan, continuation, held={spare.spare_id}, start=30, end=35)[0]
    found = continuation_source(plan, slot.assignment_id, at=32)
    assert found is not None and found[2].variant.asset_id == "old"
    assert spare_id("hdmi1", "run", spare.variant) == spare.spare_id
    assert spare_id("hdmi2", "run", spare.variant) != spare.spare_id
    remade = spare.variant.model_copy(update={"recipe_id": "f" * 64})
    assert spare_id("hdmi1", "run", remade) != spare.spare_id


def test_a_video_a_spare_named_twice_and_spares_that_part_kept_steps_are_refused():
    video = Variant(asset_id="clip", recipe_id="e" * 64, sha256="b" * 64, size=20,
                    media_type="video/mp4", width=30, height=20, duration=5)
    with pytest.raises(ValueError, match="still photo"):
        _spare("clip", variant=video)
    with pytest.raises(ValueError, match="spare named twice"):
        _plan(spares=(_spare("old"), _spare("old")))
    with pytest.raises(ValueError, match="keeps its steps"):
        _plan(spares=(_spare("old"),), keeps_steps=True)
