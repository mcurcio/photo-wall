"""All off, All on and Resume schedule pressed on the Pi's own page (decision 0061), as the Pi keeps them and
carries them out: the real `Presses` before the real OutputPowerController over the fake `ddcutil`.

The two things a press must never do are here: be lost while Central is away, and change the wall as it goes."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from node.display.test_display_power_methods import (
    OUTPUT,
    WALL_START,
    Clock,
    Display,
    Running,
    ddc,
    document,
    timetable,
    until,
)
from node.display.test_display_power_setup import DAY, HOUR, bound, setup

from appliance.display_host.bus import DISPLAY_SLICE, HoldMethod
from appliance.display_host.presses import PRESS_FILE, FilePressStore, Presses
from appliance.display_host.runner import document_feed
from contracts.node_output import (
    Power,
    decode_set_time,
    encode_output_document,
    encode_set_time,
    output_document_key,
)
from contracts.node_power import POWER_SETUP_KEY, encode_power_setup
from contracts.node_press import (
    POWER_PRESS_BYTES,
    POWER_PRESS_KEY,
    PowerPress,
    PressAsk,
    PressedFrame,
    PressOutcome,
    PressTerms,
    decode_press_answer,
    decode_stated_press,
    encode_press_ask,
    encode_press_terms,
    encode_stated_press,
)
from nodeapi.buffers import Role, role_of, table_of
from nodeapi.documents import Document
from nodeapi.envelope import MethodCall
from rules.power_press import press_of, with_press

ELEVEN_PM = WALL_START + 6 * HOUR       # London, 2026-10-12, when Night off starts
SEVEN_AM = ELEVEN_PM + 8 * HOUR
NEXT_CHANGE = PressTerms(hold_lasts="next-scheduled-change", taken=None)


@pytest.fixture
def display(tmp_path):
    return Display(tmp_path)


class Pi:
    """One start of the display program: its controller, and the presses it keeps in `folder`."""

    def __init__(self, display, folder, clock) -> None:
        self.running, self.stated = Running([ddc(display)], clock), []
        self.controller, self.display, self.clock = self.running.controller, display, clock
        self.presses = Presses(self.controller, clock, FilePressStore(folder), self.stated.append)
        self.running.connect()

    def told(self, given=None, terms: PressTerms | None = NEXT_CHANGE, placed=None) -> Pi:
        self.presses.setup(setup() if given is None else given)
        self.controller.document(OUTPUT, bound(1) if placed is None else placed)
        if terms is not None:
            self.presses.terms(terms)
        self.running.attempts(1)
        return self

    def turns(self, power: str) -> None:
        until(lambda: self.display.power == power, 15)

    def stays(self, power: str) -> None:
        writes = len(self.display.writes())
        self.clock.ticks(3)
        assert (self.display.power, len(self.display.writes())) == (power, writes)


@pytest.fixture
def start(display, tmp_path):
    clock, started = Clock(), []

    def begin() -> Pi:
        for before in started:
            before.controller.stop()
        started.append(Pi(display, tmp_path, clock))
        return started[-1]
    yield begin
    for each in started:
        each.controller.stop()


def test_a_press_holds_at_once_ends_by_itself_and_is_stated_until_central_has_it(start):
    pi = start().told()
    assert pi.presses.press(Power.OFF) is PressOutcome.TAKEN
    pi.turns("standby")
    [stated] = pi.stated[1:]
    assert (stated.power, stated.at, [(one.frame_id, decode_set_time(one.until)) for one in stated.frames]) == (
        Power.OFF, WALL_START * 1000, [("hall", ELEVEN_PM)])
    pi.clock.wall = ELEVEN_PM + 60           # its hold ended; Night off goes on
    pi.stays("standby")
    pi.clock.wall = SEVEN_AM
    pi.turns("on")
    assert pi.stated[-1] == stated           # over, and Central still has to hear of it


def test_a_restart_of_the_display_program_keeps_it(start):
    """Mutation probe: keep the press in memory only -> the display comes on."""
    start().told().presses.press(Power.OFF)
    pi = start()
    pi.told(terms=None)
    pi.turns("standby")
    assert pi.stated == []                   # not said again before Central says how a press works
    pi.presses.terms(NEXT_CHANGE)
    assert pi.stated[-1].power is Power.OFF


def test_centrals_own_hold_waits_behind_a_press_until_central_took_it_up(start):
    """The link is back and Central's older hold comes first. Mutation probe: Central's setup ends a press ->
    the display goes off and on again."""
    pi = start().told(setup(hold=(Power.OFF, None)))
    pi.turns("standby")
    pi.presses.press(Power.ON)
    pi.turns("on")
    pi.presses.setup(setup(hold=(Power.OFF, WALL_START + HOUR)))
    pi.stays("on")
    pressed = pi.stated[-1]
    pi.presses.terms(PressTerms(hold_lasts="next-scheduled-change", taken=uuid4()))      # an older press of this Pi's
    assert pi.stated[-1] == pressed
    pi.presses.setup(setup(hold=(Power.ON, ELEVEN_PM)))                                  # Central's word, with it in
    pi.presses.terms(PressTerms(hold_lasts="next-scheduled-change", taken=pressed.press_id))
    assert pi.stated[-1] is None
    pi.stays("on")
    pi.presses.setup(setup(hold=(Power.OFF, None)))
    pi.turns("standby")


def test_a_hold_that_ended_never_brings_back_the_one_it_replaced(start):
    """Mutation probe: a press goes when it ends -> Central's older "off until resumed" is back at 07:00."""
    pi = start().told(setup(hold=(Power.OFF, None)))
    pi.turns("standby")
    pi.presses.press(Power.ON)
    pi.turns("on")
    pi.clock.wall = ELEVEN_PM + 60
    pi.turns("standby")
    pi.clock.wall = SEVEN_AM + 60
    pi.turns("on")


def test_resume_pressed_with_no_clock_happens_once_the_clock_is_right(start):
    pi = start()
    pi.clock.known = False
    pi.told(setup(hold=(Power.OFF, None)), placed=bound(1, power=timetable(Power.OFF, until=WALL_START + DAY)))
    pi.turns("standby")
    pi.presses.press(None)
    pi.stays("standby")
    pi.clock.known = True
    pi.turns("on")


def test_resume_goes_back_to_the_schedule_and_until_resumed_holds(start):
    pi = start().told(setup(hold=(Power.OFF, None)), PressTerms(hold_lasts="until-resumed", taken=None))
    pi.turns("standby")
    pi.presses.press(None)
    pi.turns("on")
    assert (pi.stated[-1].power, pi.stated[-1].frames) == (None, (PressedFrame(frame_id="hall", until=None),))
    pi.presses.press(Power.OFF)
    pi.turns("standby")
    pi.clock.wall = SEVEN_AM + DAY
    pi.stays("standby")


def test_with_a_clock_not_known_to_be_right_a_hold_stands_and_resume_waits_for_central(start):
    """The document is Central's word, off for a hold of its own. Mutation probe: resume by a wrong clock ->
    the display comes on before Central says so."""
    pi = start()
    pi.clock.known = False
    pi.told(placed=bound(1, power=timetable(Power.ON, until=WALL_START + DAY)))
    pi.presses.press(Power.OFF)
    pi.turns("standby")
    assert (pi.stated[-1].at, pi.stated[-1].frames[0].until) == (None, None)
    pi.presses.press(Power.ON)
    pi.turns("on")
    pi.controller.document(OUTPUT, bound(2, power=timetable(Power.OFF, until=WALL_START + DAY)))
    pi.stays("on")
    pi.presses.press(None)
    pi.turns("standby")
    assert pi.stated[-1].power is None


def test_under_terms_it_cannot_read_centrals_setup_stands_and_the_press_stays_stated(start):
    """A newer Central's. Mutation probe: leave the press in front -> what Central says later is never seen."""
    pi = start().told()
    pi.presses.press(Power.OFF)
    pi.turns("standby")
    pi.presses.setup(setup(hold=(Power.ON, None)))
    pi.stays("standby")
    pi.presses.terms(None)
    pi.turns("on")
    assert pi.stated[-1].power is Power.OFF and pi.presses.press(Power.OFF) is PressOutcome.NOT_READY
    pi.presses.terms(NEXT_CHANGE)
    pi.turns("standby")


def test_it_takes_no_press_it_could_not_carry_out(start):
    pi = start()
    assert pi.presses.press(Power.OFF) is PressOutcome.NOT_READY             # no setup, no terms
    pi.presses.setup(setup())
    assert pi.presses.press(Power.OFF) is PressOutcome.NOT_READY             # a Central of an older release
    pi.presses.terms(NEXT_CHANGE)
    pi.controller.document(OUTPUT, document(1))
    assert pi.presses.press(Power.OFF) is PressOutcome.NO_FRAMES
    pi.controller.document(OUTPUT, bound(2))
    pi.presses.setup(None)
    assert pi.presses.press(Power.OFF) is PressOutcome.NOT_READY
    assert set(pi.stated) == {None}


@pytest.mark.parametrize("kept", [b"", b"{}", b"null", b'{"press_id":"x"}'])
def test_a_kept_press_that_does_not_read_is_none(tmp_path, kept):
    (tmp_path / PRESS_FILE).write_bytes(kept)
    assert FilePressStore(tmp_path).last() is None
    FilePressStore(tmp_path / "gone").record(press_of(uuid4(), Power.ON, setup(), "until-resumed", ["hall"], None))  # logged


# --- the feed ----------------------------------------------------------------------------------------

def _feed(there):
    order = []
    unused = SimpleNamespace(document=lambda *_: None)
    feed = document_feed(SimpleNamespace(document=lambda *_: order.append("document")), unused, unused, unused, unused, unused,
                         SimpleNamespace(setup=lambda _: order.append("setup"), terms=lambda said: order.append(said)),
                         SimpleNamespace(put_setup=lambda _: None), None, there.get)
    return feed, order


def _doc(raw: bytes) -> Document:
    return Document(raw, "central", None)


def test_what_a_document_leans_on_is_handed_over_before_it():
    """The bus hands keys over oldest first, and a key written twice at its first place. Mutation probes: drop
    either `present` -> the display shows Central's older word for a moment."""
    terms = PressTerms(hold_lasts="until-resumed", taken=UUID(int=3))
    there = {POWER_SETUP_KEY: _doc(encode_power_setup(setup())),
             output_document_key(OUTPUT): _doc(encode_output_document(bound(1)))}
    feed, order = _feed(there)
    feed(output_document_key(OUTPUT), there[output_document_key(OUTPUT)])
    assert order == ["setup", "document"]
    feed, order = _feed(there)
    feed(POWER_PRESS_KEY, _doc(encode_press_terms(terms)))
    assert order == ["setup", "document", terms]
    feed(POWER_PRESS_KEY, _doc(b'{"hold_lasts":"for-ever","taken":null}'))
    assert order[-1] is None


# --- the wire ---------------------------------------------------------------------------------------

def test_the_method_answers_what_came_of_it_once_the_press_can_be_read():
    said, asked = [], []

    async def published(key, *, timeout):
        said.append(key)
        return True

    def press(power):
        asked.append(power)
        return PressOutcome.TAKEN if power is not Power.ON else PressOutcome.NO_FRAMES

    async def call(method, power):
        return decode_press_answer(await method(MethodCall("hold", encode_press_ask(PressAsk(power=power)), "page"))).outcome

    async def run():
        method = HoldMethod()
        before = await call(method, Power.OFF)
        method.serve(press, SimpleNamespace(state=SimpleNamespace(published=published)))
        return before, [await call(method, power) for power in (Power.OFF, None, Power.ON)]
    assert asyncio.run(run()) == (PressOutcome.NOT_READY, [PressOutcome.TAKEN, PressOutcome.TAKEN, PressOutcome.NO_FRAMES])
    assert asked == [Power.OFF, None, Power.ON] and said == [POWER_PRESS_KEY] * 2


def test_the_display_lines_tables_list_the_press_and_the_largest_one_fits():
    for role in (Role.DESIRED, Role.STATE):
        [table] = [table_of(config) for config in DISPLAY_SLICE.buffers if role_of(config) is role]
        assert table.sizes[POWER_PRESS_KEY] == POWER_PRESS_BYTES
    largest = PowerPress(press_id=uuid4(), power=Power.OFF, at=2**53, frames=tuple(
        PressedFrame(frame_id=letter * 128, until=encode_set_time(WALL_START)) for letter in "ab"))
    assert decode_stated_press(encode_stated_press(largest)) == largest


@pytest.mark.parametrize("change", [
    {"frames": ()}, {"frames": (PressedFrame(frame_id="b", until=None), PressedFrame(frame_id="a", until=None))},
    {"power": None, "frames": (PressedFrame(frame_id="a", until=encode_set_time(9)),)},
    {"at": None, "frames": (PressedFrame(frame_id="a", until=encode_set_time(9)),)}, {"at": -1}, {"at": 10**400},
    {"frames": (("a", "2027-02-31T00:00:00Z"),)}])
def test_a_press_that_says_nothing_sensible_is_refused(change):
    good = {"press_id": uuid4(), "power": Power.OFF, "at": 5, "frames": (PressedFrame(frame_id="a", until=None),)}
    PowerPress(**good)
    with pytest.raises(ValueError):
        PowerPress(**{**good, **{key: tuple(PressedFrame(frame_id=one[0], until=one[1]) if type(one) is tuple else one for one in value)
                                 if key == "frames" else value for key, value in change.items()}})


def test_a_press_leaves_other_frames_alone():
    held = setup(hold=(Power.OFF, None))
    other = press_of(UUID(int=9), Power.ON, held, "until-resumed", ["attic"], WALL_START)
    assert [(hold.frame_id, hold.power) for hold in with_press(held, other).holds] == [("attic", Power.ON), ("hall", Power.OFF)]
    assert with_press(held, None) is held
