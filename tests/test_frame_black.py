"""Why a Frame is black while content is wanted: the Player's one rule (player/frame_black.py)."""
from dataclasses import replace

import pytest
from test_plane_renderer import OUTPUT, Rig, photo

from contracts.layers import PlayerReason
from contracts.node_faults import FIRST_PHOTO_WINDOW_MS
from contracts.node_frame import neutral_operations
from contracts.node_picture import DisplayLight
from contracts.tuning import TestPattern
from player.frame_black import (
    DRAWN_WITHIN_SECONDS,
    DueLayer,
    OverdueReason,
    OverdueReasons,
    frame_black,
)


def layer(order=1, *, presentation="media", secured=True, prepared=True, startable_s=None, failure=None):
    return DueLayer(presentation, (order,), secured=secured, prepared=prepared,
                    startable_s=startable_s, failure=failure)


def judged(*due, showing=False, own_drawing=False, renderer_ok=True, has_plan=True, clock_ok=True,
           unfilled=False, on_its_way=False):
    return frame_black(showing=showing, own_drawing=own_drawing, renderer_ok=renderer_ok, has_plan=has_plan,
                       clock_ok=clock_ok, due=due, unfilled=unfilled, on_its_way=on_its_way)


@pytest.mark.parametrize("kept_black", [
    {"showing": True},          # a kept photo drawn as fallback, a layer drawn at 0 lx
    {"own_drawing": True},      # a test pattern or calibration target
])
def test_a_frame_showing_or_drawing_its_own_says_nothing(kept_black):
    """Mutation probes: ignore `showing`; ignore `own_drawing`."""
    assert judged(layer(), has_plan=False, clock_ok=False, unfilled=True, **kept_black) is None


@pytest.mark.parametrize("wanted", [
    {},                                                         # a due photo
    {"has_plan": False},                                        # no plan
    {"clock_ok": False},                                        # no time
    {"unfilled": True},                                         # a photo wanted, none placed
])
def test_a_player_with_no_renderer_says_so_for_every_frame_first(wanted):
    """No renderer draws nothing, whatever was wanted: it outranks every other cause, and even
    nothing due is a statement. Mutation probe: drop the `renderer_ok` check."""
    assert judged(layer(), renderer_ok=False, **wanted) is PlayerReason.PLAYER_CANNOT_DRAW
    assert judged(renderer_ok=False) is PlayerReason.PLAYER_CANNOT_DRAW


def test_no_current_plan_outranks_everything_a_plan_would_say():
    assert judged(has_plan=False) is PlayerReason.NO_PLAN


def test_nothing_due_is_silent_unless_a_photo_was_wanted():
    """Mutation probe: no due layer treated as NO_PHOTO_FOR_IT without a span."""
    assert judged(unfilled=False) is None
    assert judged(unfilled=True) is PlayerReason.NO_PHOTO_FOR_IT


def test_a_photo_central_is_still_preparing_has_not_arrived_and_is_never_no_photo_for_it():
    """A span whose photo is on its way (Central asked for it to be prepared) is a photo not arrived
    yet, as one of the Player's own, never "no photo for this Frame"; a span no photo can be placed in
    beside it still says so. Mutation probe: read every span as `unfilled` (NO_PHOTO_FOR_IT)."""
    assert judged(on_its_way=True) is PlayerReason.PHOTO_NOT_ARRIVED
    assert judged(unfilled=True, on_its_way=True) is PlayerReason.NO_PHOTO_FOR_IT


def test_the_topmost_due_layer_decides_and_a_black_layer_is_deliberate():
    """Mutation probe: a black layer counts as content due."""
    assert judged(layer(2, presentation="black"), layer(1, secured=False)) is None
    assert judged(layer(1, presentation="black"), layer(2, secured=False)) is PlayerReason.PHOTO_NOT_ARRIVED


@pytest.mark.parametrize("due,clock_ok,expected", [
    (layer(), False, PlayerReason.NO_TIME),
    (layer(secured=False), True, PlayerReason.PHOTO_NOT_ARRIVED),
    (layer(failure="download"), True, PlayerReason.PHOTO_NOT_ARRIVED),
    (layer(failure="integrity"), True, PlayerReason.PHOTO_NOT_ARRIVED),
    (layer(failure="decode"), True, PlayerReason.PHOTO_CANNOT_BE_DRAWN),
    (layer(failure="capacity"), True, PlayerReason.PHOTO_CANNOT_BE_DRAWN),
    (layer(prepared=False), True, PlayerReason.PHOTO_NOT_ARRIVED),          # still being made ready: no failure
    (layer(prepared=False, failure="decode"), True, PlayerReason.PHOTO_CANNOT_BE_DRAWN),
    (layer(), True, PlayerReason.WAITING_TO_START),
    (layer(startable_s=0.0), True, PlayerReason.WAITING_TO_START),
    (layer(startable_s=DRAWN_WITHIN_SECONDS), True, PlayerReason.WAITING_TO_START),
    (layer(startable_s=DRAWN_WITHIN_SECONDS + .1), True, PlayerReason.PHOTO_CANNOT_BE_DRAWN),
])
def test_each_cause_of_a_due_photo(due, clock_ok, expected):
    """"Cannot be drawn" is a failure, never a photo still being made ready. Mutation probes: say it of an
    unprepared photo; say nothing (None) of one; drop the bound."""
    assert judged(due, clock_ok=clock_ok) is expected


WINDOW = FIRST_PHOTO_WINDOW_MS


def test_a_reason_is_stated_only_once_it_has_lasted_the_first_photos_window_with_the_time_it_began():
    """A healthy start finds its first photo within it and states nothing. Mutation probe: compare the
    window with `> 0` -> the first sight states it."""
    reasons, wanted = OverdueReasons(), {"HDMI-A-1": PlayerReason.PHOTO_NOT_ARRIVED}
    assert reasons.observe(wanted, 1000) == {}
    assert reasons.observe(wanted, 1000 + WINDOW - 1) == {}
    assert reasons.observe(wanted, 1000 + WINDOW) == {
        "HDMI-A-1": OverdueReason(PlayerReason.PHOTO_NOT_ARRIVED, 1000)}


def test_a_changed_reason_keeps_its_time_and_a_drawn_output_forgets_it():
    reasons = OverdueReasons()
    reasons.observe({"a": PlayerReason.NO_TIME, "b": PlayerReason.NO_PLAN}, 0)
    assert reasons.observe({"a": PlayerReason.WAITING_TO_START, "b": PlayerReason.NO_PLAN}, WINDOW) == {
        "a": OverdueReason(PlayerReason.WAITING_TO_START, 0), "b": OverdueReason(PlayerReason.NO_PLAN, 0)}
    assert set(reasons.observe({"b": PlayerReason.NO_PLAN}, WINDOW + 1)) == {"b"}
    assert set(reasons.observe({"a": PlayerReason.NO_TIME, "b": PlayerReason.NO_PLAN}, WINDOW + 2)) == {"b"}


def test_the_plane_renderer_says_when_its_last_commit_drew_a_pattern():
    """`patterned` reads the same `_patterned` rule the pattern ground is drawn by."""
    rig = Rig()
    assert rig.renderer.patterned(OUTPUT) is False               # nothing presented
    still = photo("still", start=0)
    rig.settle(still)
    assert rig.renderer.patterned(OUTPUT) is False
    white = replace(neutral_operations(OUTPUT, 1, DisplayLight(200, .01)), test_pattern=TestPattern.WHITE)
    rig.screens.operations = white
    rig.clock.tick()
    rig.settle(still)
    assert rig.renderer.patterned(OUTPUT) is True
    rig.clock.tick()
    rig.screens.admitted = False                                  # a candidate's bare ground
    assert rig.present(still).status == "pending"
    assert rig.renderer.patterned(OUTPUT) is False                # mutation probe: keep the flag
    rig.screens.admitted = True
    rig.clock.tick()
    rig.settle(still)
    assert rig.renderer.patterned(OUTPUT) is True
    rig.screens.operations = None
    rig.clock.tick()
    rig.settle(still)
    assert rig.renderer.patterned(OUTPUT) is False
