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

from appliance.display_host.runner import document_feed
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


def test_the_feed_hands_the_setup_over_then_states_it_and_refuses_a_bad_one():
    taken, stated = [], []
    unused = SimpleNamespace()
    feed = document_feed(SimpleNamespace(setup=taken.append), unused, unused, unused, unused, unused,
                         SimpleNamespace(put_setup=lambda held: stated.append((held, len(taken)))))
    wanted = setup()
    feed(POWER_SETUP_KEY, Document(encode_power_setup(wanted), "central", None))
    feed(POWER_SETUP_KEY, Document(b"{}", "central", None))
    assert (taken, stated) == ([wanted], [(wanted, 1)])
