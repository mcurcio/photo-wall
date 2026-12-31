"""The Pi keeps its displays' pictures itself (decision 0060): what it shows while Central is away, when a
display changes ports, when "Just for now" ends and when a change was being tried. The real controller over
the scripted display of test_display_picture_controls.py."""
from __future__ import annotations

import json
import threading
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

from appliance.display_host.bus import DISPLAY_SLICE
from appliance.display_host.runner import document_feed
from appliance.display_host.tried import FileTriedChanges, Tried, next_tried
from contracts.node_kept_pictures import (
    KEPT_PICTURES_BYTES,
    KEPT_PICTURES_KEY,
    DisplayPicture,
    Hold,
    KeptPicture,
    KeptPictures,
    encode_kept_pictures,
)
from contracts.node_output import DisplayIdentity
from contracts.node_picture import (
    HardwareResult,
    PictureDocument,
    SignalRange,
    WriteResult,
    encode_picture_document,
    picture_document_key,
)
from nodeapi.buffers import Role, role_of, table_of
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


def test_central_says_so_well_within_the_pis_bound():
    """A word may miss its minute by the lease of a test pattern; a slow link has the rest."""
    assert 2 * TRYING_SAID_SECONDS + 30 <= TRYING_SECONDS


def test_done_keeps_what_was_tried_and_revert_goes_back_at_once(display, running):  # noqa: F811
    run = running()
    run.offered()
    run.controller.keeps(keeps(picture(), trying=1))
    run.controller.document(OUTPUT, document(2, {"10": 46}, software(contrast=80)))
    run.reported(2)
    shows(run, 80)
    until(lambda: run.shell.last()[1] == "Brightness: display 46 %")     # the line follows the write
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


def test_just_for_now_ends_on_the_pi_and_with_central_while_its_clock_is_not_set(display, running):  # noqa: F811
    """Mutation probe: read no hold end on the Pi -> the picture stays warmer with Central away."""
    run = running()
    hold = Hold(0, 1, run.wall.now + 3600)
    run.wall.now = 0.0                              # a Pi that has not heard the time yet is behind
    run.controller.keeps(keeps(picture(), hold=hold))
    run.controller.document(OUTPUT, document(2, None, software(kelvin=6000)))
    until(lambda: bool(run.shell.sent))
    warm = run.shell.last()[0].rgb_multipliers
    assert warm != (1.0, 1.0, 1.0)
    run.controller.keeps(keeps(picture()))          # Central ends it
    until(lambda: run.shell.last()[0].rgb_multipliers == (1.0, 1.0, 1.0))
    run.controller.keeps(keeps(picture(), hold=hold))
    until(lambda: run.shell.last()[0].rgb_multipliers == warm)
    run.wall.now = hold.until
    until(lambda: run.shell.last()[0].rgb_multipliers == (1.0, 1.0, 1.0))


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


# A change being tried, when the display program restarts or the display moves ------------------------

def value(shown, code: str = "10") -> int:
    return json.loads(shown.state_path.read_text())["vcp"][code][0]


def tries(run: Running, kept: KeptPictures) -> None:
    """A person has brightness 46 and contrast 80 on the display, which reads 60."""
    run.offered()
    run.controller.keeps(kept)
    run.controller.document(OUTPUT, document(2, {"10": 46}, software(contrast=80)))
    run.reported(2)
    shows(run, 80)


def restarted(run: Running, running, kept: KeptPictures) -> Running:  # noqa: F811
    """The controller ends, and a new one reads from the bus what the last one did."""
    run.controller.stop()
    again = running(connect=False)
    again.clock.now = run.clock.now
    again.controller.keeps(kept)
    again.controller.document(OUTPUT, document(2, {"10": 46}, software(contrast=80)))
    again.connect()
    return again


def test_a_restart_neither_prolongs_a_try_nor_forgets_what_to_put_back(display, running):  # noqa: F811
    """Mutation probes: keep no `Tried` on disk -> 46 stays; count from the new start -> 80 stays."""
    run, kept = running(), keeps(picture(), trying=7)
    tries(run, kept)
    run.clock.now += TRYING_SECONDS - 10
    again = restarted(run, running, kept)
    shows(again, 80)
    again.clock.now += 10
    shows(again, 100)
    until(lambda: value(display) == 60)
    last = restarted(again, running, kept)          # and once more, Central still silent
    shows(last, 100)
    last.reported(2)
    time.sleep(1.3)
    assert display.writes() == [["10", "46"], ["10", "60"]]


class Ranges:
    """`SignalPort` whose restart ends the controller, as Weston's does."""

    def __init__(self, **in_force: SignalRange) -> None:
        self.force, self.asked = {OUTPUT: SignalRange.AUTO, OTHER: SignalRange.AUTO, **in_force}, []
        self.ended = threading.Event()

    def in_force(self, output_id):
        return self.force.get(output_id, SignalRange.AUTO)

    def requested(self, output_id):
        return self.force.get(output_id) if self.asked else None

    def restart(self, ranges):
        self.force |= ranges
        self.asked.append(dict(ranges))
        self.ended.set()
        time.sleep(1.0)
        return False


def restarts(shown, ranges: Ranges, kept: KeptPictures, documents, connected, *, seconds: float = 0.0,
             most: int = 5) -> int:
    """How often Weston restarts while Central says nothing for `seconds`: each controller is fed as
    runner.main feeds it, what the bus holds and then the displays."""
    now = 1000.0
    end = now + seconds
    while len(ranges.asked) < most:
        ranges.ended.clear()
        run = Running(shown, ranges)
        run.clock.now = now
        run.controller.start()
        run.controller.keeps(kept)
        for each in documents:
            run.controller.document(each.output_id, each)
        time.sleep(0.05)
        for output_id, identity in connected.items():
            run.connect(output_id, identity)
        while not (ended := ranges.ended.wait(1.3)) and run.clock.now < end:
            run.clock.now += 61
        now = run.clock.now
        run.controller.stop()
        if not ended:
            break
    return len(ranges.asked)


def test_a_signal_range_tried_when_central_went_away_is_put_back_once(display):  # noqa: F811
    """Each change of range restarts Weston and this program. Mutation probe: keep no `Tried` on disk ->
    each new controller tries again, and Weston restarts every three minutes for good."""
    ranges = Ranges()
    tried = PictureDocument(OUTPUT, 2, {}, software(), signal_range=SignalRange.LIMITED, light=LIGHT)
    assert restarts(display, ranges, keeps(picture(), trying=7), [tried], {OUTPUT: IDENTITY}, seconds=600) == 2
    assert [asked[OUTPUT] for asked in ranges.asked] == [SignalRange.LIMITED, SignalRange.AUTO]


def test_displays_of_different_ranges_that_swapped_ports_settle(display):  # noqa: F811
    """Mutation probe: follow the document before the display is known -> it asks for the other's range at
    every start, and Weston never stops restarting."""
    ranges = Ranges(**{OTHER: SignalRange.LIMITED})
    limited = replace(picture(), signal_range=SignalRange.LIMITED)
    kept = KeptPictures((KeptPicture(OUTPUT, IDENTITY, picture(), None, None), KeptPicture(OTHER, SPARE, limited, None, None)))
    documents = [PictureDocument(OUTPUT, 2, {}, software(), signal_range=SignalRange.AUTO, light=LIGHT),
                 PictureDocument(OTHER, 2, {}, software(), signal_range=SignalRange.LIMITED, light=LIGHT)]
    assert restarts(display, ranges, kept, documents, {OUTPUT: SPARE, OTHER: IDENTITY}) <= 2    # one for each port
    assert (ranges.force[OUTPUT], ranges.force[OTHER]) == (SignalRange.LIMITED, SignalRange.AUTO)


def test_what_is_put_back_is_the_displays_that_was_tried_on(display, running):  # noqa: F811
    """Another display takes the port after the try: it keeps its own brightness."""
    run = running()
    tries(run, KeptPictures((KeptPicture(OUTPUT, IDENTITY, picture(), None, 7), KeptPicture(OTHER, SPARE, picture(), None, None))))
    run.clock.now += TRYING_SECONDS
    until(lambda: value(display) == 60)
    run.controller.output(OUTPUT, connected=False, identity=None)
    display.vcp("10", 25, 100)
    run.connect(OUTPUT, SPARE)
    time.sleep(1.5)
    assert value(display) == 25


@pytest.mark.parametrize("away", [None, SPARE])
def test_a_display_that_goes_and_comes_back_is_still_in_the_same_try(display, running, away):  # noqa: F811
    run = running()
    tries(run, keeps(picture(), trying=7))
    run.controller.output(OUTPUT, connected=True, identity=away)
    time.sleep(0.3)
    run.connect()
    run.clock.now += TRYING_SECONDS
    shows(run, 100)
    until(lambda: value(display) == 60)
    sent = len(run.shell.sent)
    run.controller.output(OUTPUT, connected=True, identity=away)
    time.sleep(0.3)
    run.connect()                                   # and it does not begin again
    time.sleep(1.3)
    assert {operations.contrast_slope for operations, _ in run.shell.sent[sent:]} <= ({1.0} if away is None else {1.0, 0.8})


def test_a_try_given_up_between_two_writes_puts_both_back(display, running):  # noqa: F811
    run = running()
    run.offered()
    display.script(write_seconds=0.5, read_seconds=0.2)
    run.controller.keeps(keeps(picture(), trying=7))
    run.controller.document(OUTPUT, document(2, {"10": 46, "12": 30}))
    until(lambda: display.writes() == [["10", "46"]])
    run.clock.now += TRYING_SECONDS
    until(lambda: display.writes()[2:] == [["10", "60"], ["12", "50"]], timeout=15)


def test_revert_puts_the_display_back_when_its_document_never_comes(display, running):  # noqa: F811
    run = running()
    tries(run, keeps(picture(), trying=7))
    run.controller.keeps(keeps(picture()))
    until(lambda: value(display) == 60)


def test_the_report_of_what_was_put_back_still_says_what_was_there_before(display, running):  # noqa: F811
    """Central may hear only the last report: it must not take the tried 46 for the display's own."""
    run = running()
    tries(run, keeps(picture(), trying=7))
    run.clock.now += TRYING_SECONDS
    until(lambda: value(display) == 60)
    until(lambda: run.reports.latest().results["10"] == HardwareResult(WriteResult.TAKEN, 60, 60))


def test_of_two_displays_that_say_the_same_only_the_kept_one_has_its_picture(display, running):  # noqa: F811
    """The second is on a port no Frame has. Mutation probe: find a display by what it says alone -> it
    takes the first one's brightness."""
    run = running()
    run.controller.keeps(keeps(picture({"10": 46}, software(contrast=80))))
    run.controller.document(OUTPUT, document(2, {"10": 46}, software(contrast=80)))
    run.controller.document(OTHER, document(2, None, software(), output_id=OTHER))
    run.connect(OTHER, IDENTITY)
    shows(run, 80)
    run.reported(2, OTHER)
    shows(run, 100, OTHER)
    run.controller.output(OUTPUT, connected=False, identity=None)       # it left, so the other may be it
    shows(run, 80, OTHER)


def test_what_is_remembered_of_a_change_being_tried():
    """The rules of tried.py, one by one."""
    def after(tried, trying, change, *, now=600.0, kept=None, identity=IDENTITY, carried_out=False):
        return next_tried(tried, KeptPicture(OUTPUT, identity, kept or picture(), None, trying),
                          document(change, {"10": 46}), carried_out=carried_out, now=now)
    tried = Tried(IDENTITY, 7, 2, 500.0, {"10": 60})
    assert after(tried, 7, 2) == tried                                          # the same word: nothing heard
    assert after(tried, 8, 2) == replace(tried, said=8, heard=600.0)
    assert after(tried, 7, 3) == replace(tried, change=3, heard=600.0)          # an edit is a word too
    assert after(tried, 7, 2, identity=SPARE) == Tried(SPARE, 7, 2, 600.0, {})  # another display's try
    assert after(tried, None, 2, kept=picture({"10": 46})) is None              # Done
    over = replace(tried, over=True)
    assert after(tried, None, 2) == over and not over.live(500.0)               # Revert
    assert after(over, None, 3) == over and after(over, None, 3, carried_out=True) is None
    assert after(over, 9, 3) == Tried(IDENTITY, 9, 3, 600.0, {})                # the next one starts afresh
    assert over.put_back(document(2, {"12": 20})) == {"10": 60}
    assert over.put_back(document(3, {"12": 20})) == {"10": 60, "12": 20}


def test_a_record_that_does_not_read_or_is_of_another_start_is_none(tmp_path):
    store = FileTriedChanges(tmp_path)
    tried = Tried(IDENTITY, 7, 2, 500.0, {"10": 60})
    store.record(OUTPUT, tried)
    assert store.last(OUTPUT) == tried and store.last(OTHER) is None
    kept = KeptPicture(OUTPUT, IDENTITY, picture(), None, 7)
    assert next_tried(tried, kept, None, carried_out=False, now=600.0) == tried
    assert next_tried(tried, kept, None, carried_out=False, now=20.0) == Tried(IDENTITY, 7, 0, 20.0, {})
    (tmp_path / f"tried-{OUTPUT}.json").write_text('{"said": 7}')
    assert store.last(OUTPUT) is None
    store.record(OUTPUT, None)
    assert list(tmp_path.iterdir()) == []


def test_the_pictures_are_handed_over_before_a_picture_document_that_was_written_earlier():
    """The bus hands over the oldest key first. Mutation probe: route by key alone -> the document is first."""
    order = []
    unused = SimpleNamespace()
    there = {KEPT_PICTURES_KEY: Document(encode_kept_pictures(keeps(picture())), "central", None)}
    feed = document_feed(unused, SimpleNamespace(keeps=lambda kept: order.append("kept"),
                                                 document=lambda output_id, wanted: order.append("document")),
                         unused, unused, unused, unused, unused, unused, SimpleNamespace(put_kept=lambda kept: None), there.get)
    for change in (2, 3):
        feed(picture_document_key(OUTPUT), Document(encode_picture_document(document(change)), "central", None))
    assert order == ["kept", "document", "document"]


def test_the_display_lines_tables_list_the_pictures():
    for role in (Role.DESIRED, Role.STATE):
        [table] = [table_of(config) for config in DISPLAY_SLICE.buffers if role_of(config) is role]
        assert table.sizes[KEPT_PICTURES_KEY] == KEPT_PICTURES_BYTES


def test_the_feed_hands_the_pictures_over_then_states_them_and_refuses_a_bad_one():
    taken, stated = [], []
    unused = SimpleNamespace()
    feed = document_feed(unused, SimpleNamespace(keeps=taken.append), unused, unused, unused, unused, unused, unused,
                         SimpleNamespace(put_kept=lambda kept: stated.append((kept, len(taken)))), lambda key: None)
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
