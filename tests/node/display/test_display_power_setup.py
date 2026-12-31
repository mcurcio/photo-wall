"""The Pi works its on and off times out itself from the power setup it holds (decision 0059).

The harness of test_display_power_timetable.py: the real OutputPowerController over the fake `ddcutil`, a fake
clock with both readings. The document is what an older Pi goes by; with a setup the Pi uses its own times.
"""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID

import pytest
from node.display.test_display_power_methods import (
    OUTPUT,
    WALL_START,
    Clock,
    Display,
    Running,
    console_off,
    ddc,
    document,
    timetable,
    until,
)
from support.house_time import EVERY_DAY, LONDON, at

from appliance.display_host.output_power import PiClock
from appliance.display_host.runner import document_feed, feed_present
from contracts.house_time import ClockAt
from contracts.node_output import Darkness, InForceKind, OutputBinding, Power, encode_set_time
from contracts.node_power import POWER_SETUP_KEY, FrameHold, PowerSetup, encode_power_setup
from contracts.power_policy import AllFrames, NightOffDraft
from nodeapi.documents import Document

HOUR, DAY = 3600, 86400
ELEVEN_PM = WALL_START + 6 * HOUR       # London, 2026-10-12
HALL = OutputBinding("hall", 1, 1)


def setup(*, off: str = "23:00", hold: tuple[Power, float | None] | None = None,
          darkness: Darkness = Darkness.DISPLAY_OFF) -> PowerSetup:
    holds = () if hold is None else (FrameHold(
        frame_id="hall", hold_id=UUID(int=1), power=hold[0],
        until=None if hold[1] is None else encode_set_time(int(hold[1]))),)
    return PowerSetup(house=LONDON, holds=holds, night_off=NightOffDraft(
        off=ClockAt(time=off), on=ClockAt(time="07:00"), days=EVERY_DAY, frames=AllFrames(), darkness=darkness))


def bound(change: int, **parts):
    return replace(document(change, **parts), binding=HALL)


@pytest.fixture
def display(tmp_path):
    return Display(tmp_path)


@pytest.fixture
def pi(display):
    subject = Running([ddc(display)], Clock())
    subject.connect()
    yield subject
    subject.controller.stop()


def in_force(pi):
    return pi.controller.report(OUTPUT).in_force


def test_the_pi_keeps_night_off_long_after_centrals_seven_days(pi, display):
    """Mutation probe: never work the times out again (`still_serves` always true) -> ran out in November."""
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1))
    pi.attempts(1)
    for evening, morning in (("2026-10-12", "2026-10-13"), ("2026-10-21", "2026-10-22"), ("2026-11-21", "2026-11-22")):
        pi.clock.wall = at(LONDON, f"{evening}T23:01")
        until(lambda: display.power == "standby" and in_force(pi).power is Power.OFF, 15)
        assert in_force(pi).kind is InForceKind.TIMETABLE
        pi.clock.wall = at(LONDON, f"{morning}T07:01")
        until(lambda: display.power == "on" and in_force(pi).power is Power.ON, 15)


def test_the_pis_own_times_win_over_the_documents(pi, display):
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1, power=timetable(Power.OFF)))
    pi.attempts(1)
    assert (in_force(pi).power, display.writes()) == (Power.ON, [])


def test_without_a_setup_the_documents_times_are_kept(pi, display):
    """A Central of an older release sends no setup."""
    pi.controller.document(OUTPUT, bound(1, power=timetable(Power.ON, (ELEVEN_PM, Power.OFF), until=ELEVEN_PM + DAY)))
    pi.attempts(1)
    pi.clock.wall = ELEVEN_PM
    until(lambda: display.power == "standby", 15)
    pi.clock.wall = ELEVEN_PM + DAY
    until(lambda: in_force(pi).kind is InForceKind.TIMETABLE_RAN_OUT, 15)


def test_all_off_acts_at_once_and_ends_by_itself(pi, display):
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1))
    pi.attempts(1)
    pi.controller.setup(setup(hold=(Power.OFF, WALL_START + HOUR)))
    until(lambda: display.power == "standby", 15)
    pi.clock.wall = WALL_START + HOUR
    until(lambda: display.power == "on" and in_force(pi).power is Power.ON, 15)


def test_a_setup_that_wants_the_same_writes_and_attempts_nothing(pi, display):
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1))
    attempts = len(pi.attempts(1))
    pi.controller.setup(setup(off="22:00"))
    pi.controller.setup(setup(off="22:00", hold=(Power.ON, None)))
    pi.clock.ticks()
    assert (len(pi.sink.attempts), display.writes()) == (attempts, [])


def test_the_clock_set_back_works_the_times_out_again(pi, display):
    pi.clock.wall = ELEVEN_PM + 60
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1))
    until(lambda: display.power == "standby", 15)
    pi.clock.wall = WALL_START
    until(lambda: display.power == "on", 15)


def test_the_console_test_stays_on_top_and_an_unbound_port_is_on(pi, display):
    pi.controller.setup(setup(hold=(Power.OFF, None)))
    pi.controller.document(OUTPUT, document(1))
    pi.attempts(1)
    assert (in_force(pi).power, display.power) == (Power.ON, "on")
    pi.controller.document(OUTPUT, document(2, test=console_off(300)))
    until(lambda: display.power == "standby" and in_force(pi).kind is InForceKind.TEST, 15)
    pi.clock.now += 300
    until(lambda: display.power == "on", 15)


def test_while_its_clock_is_not_right_the_pi_follows_centrals_word(pi, display):
    """No time server answers: the Pi's clock says 17:00 at night. Central writes `off` at 23:00 house time, and
    the Pi goes by it; once its clock is right, by its own times. Mutation probe: `_own` ignores
    `time_known` -> the display stays on."""
    pi.clock.known = False
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1, power=timetable(Power.OFF, until=WALL_START + DAY)))
    pi.attempts(1)
    until(lambda: display.power == "standby" and in_force(pi).power is Power.OFF, 15)
    pi.clock.known = True
    until(lambda: display.power == "on" and in_force(pi).power is Power.ON, 15)
    pi.clock.known = False
    until(lambda: display.power == "standby" and in_force(pi).power is Power.OFF, 15)
    pi.clock.wall = WALL_START + DAY           # Central's times have run out: its own again, at 17:00 the next day
    until(lambda: display.power == "on" and in_force(pi).power is Power.ON, 15)


def test_a_setup_the_pi_cannot_read_leaves_it_with_centrals_times(pi, display):
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1, power=timetable(Power.OFF)))
    pi.attempts(1)
    pi.controller.setup(None)
    until(lambda: display.power == "standby" and in_force(pi).power is Power.OFF, 15)


def test_a_change_that_comes_during_a_look_keeps_its_number(pi, display):
    """All off sends the setup, then the document. Mutation probe: a look ends with its own document's
    number -> the report answers change 1 for good."""
    pi.controller.setup(setup())
    pi.controller.document(OUTPUT, bound(1))
    pi.attempts(1)
    adapter = pi.controller._adapters[next(iter(pi.controller._adapters))]
    carry_out = adapter.set

    during = []

    def set_while_the_document_comes(output_id, power, *, timeout):
        pi.controller.document(OUTPUT, bound(2, power=timetable(Power.OFF)))
        during.append(pi.controller.report(OUTPUT).for_change)
        return carry_out(output_id, power, timeout=timeout)

    adapter.set = set_while_the_document_comes
    pi.controller.setup(setup(hold=(Power.OFF, None)))
    until(lambda: display.power == "standby" and in_force(pi).power is Power.OFF, 15)
    assert (during, pi.controller.report(OUTPUT).for_change) == ([1], 2)      # never said before it is done


def test_a_darkness_that_changes_during_the_first_look_is_carried_out(pi, display):
    """Mutation probe: a look that ends asks for no other (`_came_meanwhile`) -> no curtain, for good."""
    held = {"hold": (Power.OFF, None)}
    adapter = next(iter(pi.controller._adapters.values()))
    carry_out = adapter.set

    def set_while_the_setup_changes(output_id, power, *, timeout):
        pi.controller.setup(black)
        return carry_out(output_id, power, timeout=timeout)

    wanted = setup(**held)
    black = wanted.model_copy(update={
        "night_off": wanted.night_off.model_copy(update={"darkness": Darkness.BLACK_PICTURE})})
    adapter.set = set_while_the_setup_changes
    pi.controller.setup(wanted)
    pi.controller.document(OUTPUT, bound(1))
    until(lambda: pi.black.shown(OUTPUT) is True, 15)


@pytest.mark.parametrize("verdict,known", [("synchronised", True), ("unsynchronised", False), (None, True)])
def test_the_kernels_word_decides_whose_times_are_followed(monkeypatch, verdict, known):
    monkeypatch.setattr("appliance.display_host.output_power.wall_clock_state", lambda: verdict)
    assert PiClock().time_known() is known


def test_what_was_there_before_the_callback_never_undoes_what_came_since():
    old, new = (Document(value, "central", None) for value in (b"old", b"new"))
    present, fed = {"power": old}, []

    def feed(key, document):
        fed.append(document)
        present[key] = new          # the session's thread took up a newer one meanwhile

    feed_present(present.get, "power", feed)
    feed_present({}.get, "power", feed)
    assert fed == [old, new]


def test_the_feed_hands_the_setup_over_then_states_it_and_refuses_a_bad_one():
    taken, stated = [], []
    unused = SimpleNamespace()
    feed = document_feed(unused, unused, unused, unused, unused, unused, SimpleNamespace(setup=taken.append),
                         SimpleNamespace(put_setup=lambda held: stated.append((held, len(taken)))), None, lambda key: None)
    wanted = setup()
    feed(POWER_SETUP_KEY, Document(encode_power_setup(wanted), "central", None))
    feed(POWER_SETUP_KEY, Document(b"{}", "central", None))
    assert (taken, stated) == ([wanted, None], [(wanted, 1), (None, 2)])
