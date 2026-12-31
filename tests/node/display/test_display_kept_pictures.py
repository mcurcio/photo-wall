"""The Pi keeps its displays' pictures itself (decision 0060): what it shows while Central is away, when a
display changes ports, when "Just for now" ends and when a change was being tried. The real controller over
the scripted display of test_display_picture_controls.py."""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from node.display.fake_ddcutil import OTHER, OUTPUT
from node.display.test_display_picture_controls import (
    IDENTITY,
    LIGHT,
    Running,
    display,  # noqa: F401 (a fixture)
    document,
    running,  # noqa: F401 (a fixture)
    software,
    until,
)

from appliance.display_host.runner import document_feed
from contracts.node_kept_pictures import (
    KEPT_PICTURES_KEY,
    DisplayPicture,
    Hold,
    KeptPicture,
    KeptPictures,
    encode_kept_pictures,
)
from contracts.node_output import DisplayIdentity
from contracts.node_picture import SignalRange
from nodeapi.documents import Document
from rules.kept_pictures import TRYING_SAID_SECONDS, TRYING_SECONDS

SPARE = DisplayIdentity("SAM", 100, "SPARE", "S1")


def picture(hardware=None, wanted=None, light=LIGHT) -> DisplayPicture:
    return DisplayPicture(hardware or {}, wanted or software(), SignalRange.AUTO, light)


def keeps(kept: DisplayPicture, *, output_id=OUTPUT, identity=IDENTITY, hold=None, trying=None) -> KeptPictures:
    return KeptPictures((KeptPicture(output_id, identity, kept, hold, trying),))


def shows(run: Running, contrast: int, output_id: str = OUTPUT) -> None:
    """The shell was last asked for this contrast on the port."""
    def asked():
        with run.shell.lock:
            sent = [operations for operations, _ in run.shell.sent if operations.output_id == output_id]
        return bool(sent) and sent[-1].contrast_slope == contrast / 100
    until(asked)


def test_a_change_central_stopped_speaking_of_is_given_up_and_the_display_put_back(display, running):  # noqa: F811
    """A person is trying brightness 46 and contrast 80 when Central goes away: past the bound the Pi shows
    its kept picture and writes the 60 it read before. Mutation probe: never end a try -> it stays at 46."""
    run = running()
    run.offered()
    kept = picture(wanted=software(contrast=110))
    run.controller.keeps(keeps(kept, trying=7))
    run.controller.document(OUTPUT, document(2, {"10": 46}, software(contrast=80)))
    shows(run, 80)
    until(lambda: display.writes() == [["10", "46"]])
    run.reported(2)
    run.clock.now += TRYING_SECONDS - 1
    time.sleep(1.3)                                 # past the worker's look
    assert run.shell.last()[0].contrast_slope == 0.8 and display.writes() == [["10", "46"]]
    run.clock.now += 1
    shows(run, 110)
    until(lambda: display.writes() == [["10", "46"], ["10", "60"]])

    run.controller.keeps(keeps(kept, trying=9))     # Central is back, and the person still at it
    shows(run, 80)
    until(lambda: display.writes()[2:] == [["10", "46"]])


def test_central_saying_so_again_keeps_a_change_being_tried(display, running):  # noqa: F811
    run = running()
    kept = picture(wanted=software(contrast=110))
    run.controller.keeps(keeps(kept, trying=1))
    run.controller.document(OUTPUT, document(2, None, software(contrast=80)))
    shows(run, 80)
    for said in range(2, 7):
        run.clock.now += 2 * TRYING_SAID_SECONDS    # the longest gap: a keepalive just missed the minute
        run.controller.keeps(keeps(kept, trying=said))
    time.sleep(1.3)
    assert run.shell.last()[0].contrast_slope == 0.8


def test_done_keeps_what_was_tried_and_revert_goes_back_at_once(display, running):  # noqa: F811
    run = running()
    run.offered()
    run.controller.keeps(keeps(picture(), trying=1))
    run.controller.document(OUTPUT, document(2, {"10": 46}, software(contrast=80)))
    run.reported(2)
    shows(run, 80)
    sent = len(run.shell.sent)
    run.controller.keeps(keeps(picture({"10": 46}, software(contrast=80))))         # Done
    time.sleep(1.3)
    assert len(run.shell.sent) == sent and display.writes() == [["10", "46"]]       # nothing moves
    run.controller.keeps(keeps(picture({"10": 46}, software(contrast=80)), trying=2))
    run.controller.document(OUTPUT, document(3, {"10": 30}, software(contrast=70)))
    shows(run, 70)
    until(lambda: display.writes()[1:] == [["10", "30"]])
    run.controller.keeps(keeps(picture({"10": 46}, software(contrast=80))))         # Revert, its document still on the way
    shows(run, 80)
    until(lambda: display.writes()[2:] == [["10", "46"]])


def test_a_code_put_back_once_by_the_document_is_written(display, running):  # noqa: F811
    """Revert's one-time instruction (a code the kept picture does not set) still reaches the display."""
    run = running()
    run.offered()
    run.controller.keeps(keeps(picture()))
    run.controller.document(OUTPUT, document(4, {"10": 33}))
    run.reported(4)
    assert display.writes() == [["10", "33"]]


def test_just_for_now_ends_on_the_pi_and_waits_for_central_while_its_clock_is_not_right(display, running):  # noqa: F811
    """Mutation probe: read no hold end on the Pi -> the picture stays warmer with Central away."""
    run = running()
    hold = Hold(0, 1, run.wall.now + 3600)
    run.controller.keeps(keeps(picture(), hold=hold))
    warmer = document(2, None, software(kelvin=6000))
    run.controller.document(OUTPUT, warmer)
    until(lambda: bool(run.shell.sent))
    warm = run.shell.last()[0].rgb_multipliers
    assert warm != (1.0, 1.0, 1.0)
    run.wall.known, run.wall.now = False, hold.until + 1
    time.sleep(1.3)
    assert run.shell.last()[0].rgb_multipliers == warm
    run.wall.known = True
    until(lambda: run.shell.last()[0].rgb_multipliers != warm)


def test_each_display_takes_its_own_picture_to_the_port_it_is_moved_to(display, running):  # noqa: F811
    """The two cables are swapped with Central away: each picture follows its display, and a code only the
    document about the other display carries is not written."""
    run = running(connect=False)
    run.controller.keeps(KeptPictures((
        KeptPicture(OUTPUT, IDENTITY, picture(wanted=software(contrast=110)), None, None),
        KeptPicture(OTHER, SPARE, picture(wanted=software(contrast=70)), None, None))))
    run.controller.document(OUTPUT, document(2, {"12": 20}, software(contrast=110)))
    run.controller.document(OTHER, document(2, None, software(contrast=70), output_id=OTHER))
    run.connect(OUTPUT, SPARE)
    run.connect(OTHER, IDENTITY)
    shows(run, 70, OUTPUT)
    shows(run, 110, OTHER)
    run.offered()
    run.reported(2)
    assert display.writes() == []
    run.controller.output(OUTPUT, connected=False, identity=None)       # unplugged: what it shows stays
    time.sleep(1.3)
    shows(run, 70, OUTPUT)


def test_a_display_nothing_is_kept_for_is_served_by_the_document(display, running):  # noqa: F811
    run = running()
    run.controller.keeps(keeps(picture(wanted=software(contrast=110)), identity=SPARE))
    run.controller.document(OUTPUT, document(2, None, software(contrast=80)))
    shows(run, 80)
    run.controller.keeps(None)
    run.controller.document(OUTPUT, document(3, None, software(contrast=90)))
    shows(run, 90)


def test_the_feed_hands_the_pictures_over_then_states_them_and_refuses_a_bad_one():
    taken, stated = [], []
    unused = SimpleNamespace()
    feed = document_feed(unused, SimpleNamespace(keeps=taken.append), unused, unused, unused, unused, unused,
                         SimpleNamespace(put_kept=lambda kept: stated.append((kept, len(taken)))))
    wanted = keeps(picture({"10": 46}), hold=Hold(1, -1, 1_800_000_000.5), trying=3)
    feed(KEPT_PICTURES_KEY, Document(encode_kept_pictures(wanted), "central", None))
    feed(KEPT_PICTURES_KEY, Document(b'{"displays":[],"more":1}', "central", None))
    assert (taken, stated) == ([wanted, None], [(wanted, 1), (None, 2)])


@pytest.mark.parametrize("bad", [
    lambda kept: replace(kept, output_id="HDMI-A-9"), lambda kept: replace(kept, trying=-1),
    lambda kept: replace(kept, hold=Hold(3, 0, 1.0)), lambda kept: replace(kept, picture=picture({"D6": 1}))])
def test_what_is_kept_is_valid_by_construction(bad):
    with pytest.raises(ValueError):
        bad(KeptPicture(OUTPUT, IDENTITY, picture(), None, None))


def test_the_largest_pictures_fit_the_line():
    """Four displays, every setting at its longest, with a correction that is no identity."""
    from contracts.display_correction import TONE_KNOTS, TONE_MAX, DisplayCorrection
    from contracts.node_output import OUTPUT_IDS
    from contracts.node_picture import LEVEL_MAX, PICTURE_LIST, DisplayLight, SoftwarePicture
    curve = tuple([0] + [TONE_MAX - TONE_KNOTS + 1 + knot for knot in range(1, TONE_KNOTS)])
    third = 0.333333333333333
    correction = DisplayCorrection((curve,) * 3, (1 - 2 * third, third, third) * 3)
    full = DisplayPicture({code: LEVEL_MAX for code in PICTURE_LIST}, SoftwarePicture(150, 9300, 26),
                          SignalRange.LIMITED, DisplayLight(19999.99999999999, 0.0123456789012345, 0.0123456789012345), correction)
    identity = DisplayIdentity("SAM", 65535, "é" * 13, "é" * 32)
    encode_kept_pictures(KeptPictures(tuple(
        KeptPicture(output_id, identity, full, Hold(-2, -2, 1_800_000_000.123456), 10 ** 9)
        for output_id in sorted(OUTPUT_IDS))))
