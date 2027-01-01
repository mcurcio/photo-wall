"""The setup file (decision 0066): the built-in one is whole, each check refuses what it must, and every sample
picture can be drawn at every step it stands for."""
from __future__ import annotations

import pytest

from central.frame_setup import setup_file
from central.frame_setup.flow import Sitting, step_of
from central.frame_setup.model import Kind, Screen
from central.frame_setup.samples import sketch
from central.frame_setup.setup_file import Sample, StepWords, built_in
from central.frame_setup.tools import STEPS, Ask, StepId, ToolId

CONTROLS = setup_file.common_controls(built_in().tvs)
BAND = built_in().steps[StepId.BAND]


def test_the_built_in_file_is_whole():
    assert setup_file.file_problems(built_in()) == {}


def test_every_step_is_asked_by_some_sitting():
    assert {step_of(sitting) for sitting in SITTINGS} == set(StepId)


@pytest.mark.parametrize("change, why", [
    ({"buttons": {"even": "Even", "patchy": "Patchy"}}, "buttons"),
    ({"buttons": {**BAND.buttons, "maybe": "Maybe"}}, "buttons"),
    ({"say": ("Look at {lamp}.",)}, "nothing fills"),
    ({"say": ("Lower {tv.brightness}.",)}, "nothing fills"),                # no step of the remote
    ({"right": None}, "no sample"),
    ({"wrong": (Sample(caption="Patches", shade={5: 1.0}),)}, "a part that is not there"),
    ({"hints": {"came-back": "Again."}}, "hints"),
])
def test_words_that_do_not_fit_their_step_are_told_apart(change, why):
    assert why in (setup_file.step_problem(StepId.BAND, BAND.model_copy(update=change), CONTROLS) or "")


def test_a_tvs_control_has_to_have_a_name_on_any_tv():
    words = built_in().steps[StepId.BRIGHTNESS]
    assert setup_file.step_problem(StepId.BRIGHTNESS, words, CONTROLS) is None
    assert "nothing fills" in (setup_file.step_problem(StepId.BRIGHTNESS, words, ()) or "")
    photo = StepWords(title="Photo", say=("Look.",), buttons={"done": "Done"}, right=Sample(caption="Right"))
    assert "no test picture" in (setup_file.step_problem(StepId.TV_PHOTO, photo, CONTROLS) or "")


@pytest.mark.parametrize("path, fits", [
    ((ToolId.TV_SETTINGS, ToolId.BRIGHTNESS, ToolId.GREYS, ToolId.DIFFERENCE), True),
    ((ToolId.SEAT,), True),
    ((ToolId.GREYS, ToolId.TV_SETTINGS), False),
    ((ToolId.LAMPS,), False),
    ((ToolId.TV_SETTINGS, ToolId.TV_SETTINGS), False),
    ((), False),
])
def test_a_path_starts_with_the_tv(path, fits):
    assert (setup_file.path_problem(path) is None) is fits


def test_a_tv_is_named_as_its_maker_names_it():
    file = built_in()
    samsung, other = (setup_file.controls_of(file, name) for name in ("Samsung QN43Q8F", "LG C4"))
    assert samsung["brightness"].name == "Brightness" and other["brightness"].name != "Brightness"
    assert setup_file.controls_of(file, None) == other
    assert setup_file.filled("Lower {tv.brightness}, {lamp}.", {"lamp": "{lamp}"}, samsung) == "Lower Brightness, {lamp}."


def _sittings() -> list[Sitting]:
    """One sitting at every step."""
    one, hung = Sitting(tool=ToolId.ROOM, ask=Ask.PAD, kind=Kind.ROOM), (1, 2, 3)
    lamp = Sitting(tool=ToolId.LAMPS, ask=Ask.PAD, kind=Kind.LIGHT, light="sofa", hung=hung, card=2)
    day = Sitting(tool=ToolId.DAYLIGHT, ask=Ask.PAD, kind=Kind.DAYLIGHT, hung=hung, card=3)
    brightness = Sitting(tool=ToolId.BRIGHTNESS, ask=Ask.PAD, kind=Kind.ANCHOR)
    plain = [Sitting(tool=ToolId.BLACK, ask=ask) for ask in Ask if ask not in (Ask.PAD, Ask.COMPARE, Ask.WHERE, Ask.NEXT)]
    return [
        *plain, *(sitting.model_copy(update={"again": True}) for sitting in plain if sitting.ask in (Ask.BAND, Ask.HOLDS)),
        Sitting(tool=ToolId.LAMPS, ask=Ask.HANG, hung=hung), Sitting(tool=ToolId.DIFFERENCE, ask=Ask.DIFFERENCE, plain_lux=90.0),
        one, brightness, brightness.model_copy(update={"by_phone": True}), lamp, lamp.model_copy(update={"low": True}), day,
        *(lamp.model_copy(update={"kind": kind, "card": 1}) for kind in (Kind.REST, Kind.TOGETHER, Kind.ROOM)),
        *(sitting.model_copy(update={"ask": ask}) for sitting in (lamp, day) for ask in (Ask.WHERE, Ask.COMPARE)),
        lamp.model_copy(update={"ask": Ask.NEXT}), lamp.model_copy(update={"ask": Ask.NEXT, "queue": ("shelf",)}),
        *(Sitting(tool=ToolId.WHITES, ask=Ask.WHITE, row=row) for row in range(4))]


SITTINGS = _sittings()


@pytest.mark.parametrize("screen", [Screen(3840, 2160, (400, 0, 3040, 2160), .25), Screen(1080, 1920, (60, 300, 960, 1300), None)])
def test_every_sample_is_a_picture_of_its_own(screen):
    """Each wrong one differs from the right one where it is looked at (mutation probe: draw the shade nowhere)."""
    for sitting in SITTINGS:
        step = step_of(sitting)
        words = built_in().steps[step]
        if words.right is None:
            assert STEPS[step].parts is None
            continue
        right = sketch(sitting, screen, words.right)
        for picture in (right, *(sketch(sitting, screen, sample) for sample in words.wrong)):
            left, top, width, height = picture.view
            assert width > 0 and height > 0 and left + width <= screen.width + 1e-6 and top + height <= screen.height + 1e-6
            assert all(box.at[2] > 0 and box.at[3] > 0 for box in picture.boxes)
        assert all(sketch(sitting, screen, sample).boxes != right.boxes for sample in words.wrong), step


def test_an_even_band_has_no_seams():
    """Five patches that look alike are one shape: a seam one pixel wide reads as a fault."""
    [band] = [box for box in sketch(Sitting(tool=ToolId.GREY_BAND, ask=Ask.BAND), Screen(1601, 901, (0, 0, 1601, 901), None),
                                    BAND.right).boxes[1:2]]
    assert band.at[2] > 1100
