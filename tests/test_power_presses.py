"""A press on a Pi's own page, as Central takes it up (decision 0061): once, in order with what was said here
since, and on the Pi's own Frames alone. The house of test_power_requests.py ("living" follows Night off,
"hall" does not), its API and its documents; the press comes as the Node's link commits it.

Mutation probes: let the last to arrive win; count a press from when it is heard; take one twice; hold a Frame
of another Pi: each fails here."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from support.node_statements import link_commits
from test_display_identity import _bind, _frame, enroll_pi
from test_power_requests import (  # noqa: F401 (the fixture)
    HALL,
    LIVING,
    SERIAL,
    THREE_PM,
    house,
    local,
)

from central.coordination import OutputLossLedger
from central.infra import display_store, power_store
from central.infra.display_store import (
    REPORT_STREAM,
    REPORT_SUBJECT,
    DisplayWakes,
    OutputReportJudge,
)
from contracts.node_link import Pipe
from contracts.node_output import Power, encode_set_time
from contracts.node_power import POWER_SETUP_KEY, decode_power_setup
from contracts.node_press import (
    POWER_PRESS_KEY,
    PowerPress,
    PressedFrame,
    PressTerms,
    decode_press_terms,
    encode_stated_press,
)
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read

ELEVEN_PM, SEVEN_AM = local("2026-10-12T23:00"), local("2026-10-13T07:00")


class Pi:
    """The Node's link: each `states` is one read of its display line, of these values."""

    def __init__(self, house, serial: str = SERIAL) -> None:  # noqa: F811
        self.house, self.serial, self.seq = house, serial, 0

    def states(self, *presses: PowerPress | None, raw: bytes | None = None) -> None:
        reads = tuple(Read(Token("epoch", self.seq + step), REPORT_SUBJECT + POWER_PRESS_KEY, {}, value)
                      for step, value in enumerate([encode_stated_press(press) for press in presses] if raw is None else [raw], 1))
        self.seq += len(reads)
        judge = OutputReportJudge(DisplayWakes(), losses=OutputLossLedger())
        link_commits(self.house.registry.db, self.serial, Pipe.FLEET, REPORT_STREAM, Batch(reads, reads[-1].token, False),
                     {REPORT_STREAM: judge})

    def terms(self) -> PressTerms:
        return decode_press_terms(self.house.documents()[POWER_PRESS_KEY])


def pressed(power: Power | None, at: float | None = THREE_PM, *, until: float | None = ELEVEN_PM,
            frames: tuple[str, ...] = (HALL, LIVING), press_id: UUID | None = None) -> PowerPress:
    ends = None if until is None or power is None or at is None else encode_set_time(int(until))
    return PowerPress(press_id=press_id or uuid4(), power=power, at=None if at is None else int(at * 1000),
                      frames=tuple(PressedFrame(frame_id=each, until=ends) for each in frames))


def held(house) -> dict[str, tuple[str, float | None, str]]:  # noqa: F811
    return {frame_id: (hold["power"], hold["until_at"], hold["source"]["kind"]) for hold in house.holds()
            for frame_id in hold["frame_ids"]}


@pytest.fixture
def pi(house, monkeypatch):  # noqa: F811
    monkeypatch.setattr(display_store, "_CLOCK", house.clock)      # the link's commit reads the house's clock too
    return Pi(house)


def test_a_press_becomes_centrals_hold_and_the_pi_is_told_after_what_it_changed(house, pi):  # noqa: F811
    assert pi.terms() == PressTerms(hold_lasts="next-scheduled-change", taken=None)
    house.clock.now = THREE_PM + 600
    press = pressed(Power.OFF)
    pi.states(press)
    assert held(house) == dict.fromkeys((HALL, LIVING), ("off", ELEVEN_PM, "pi"))
    assert {hold["started_at"] for hold in house.holds()} == {THREE_PM}
    sent = house.documents()
    assert list(sent)[-1] == POWER_PRESS_KEY                # its end on the Pi comes after everything it changed
    assert {hold.hold_id for hold in decode_power_setup(sent[POWER_SETUP_KEY]).holds} == {press.press_id}
    assert pi.terms().taken == press.press_id


def test_the_newer_word_wins_whichever_arrives_last(house, pi):  # noqa: F811
    house.clock.now = THREE_PM + 60
    house.hold("on", uuid4())
    house.clock.now = THREE_PM + 600
    older, newer = pressed(Power.OFF), pressed(Power.OFF, THREE_PM + 120)
    pi.states(older)
    assert {kind for _power, _until, kind in held(house).values()} == {"console"}
    assert pi.terms().taken == older.press_id               # heard, and too late: the Pi drops it
    pi.states(newer)
    assert held(house) == dict.fromkeys((HALL, LIVING), ("off", ELEVEN_PM, "pi"))


def test_a_resume_or_a_hold_that_ended_here_is_still_the_newer_word(house, pi):  # noqa: F811
    """Neither leaves a hold's row. Mutation probe: put a press in order with the hold's row alone."""
    house.hold("off", uuid4())
    house.clock.now = THREE_PM + 60
    house.resume(LIVING)
    house.clock.now = SEVEN_AM + 60                         # hall's hold, pressed at three, has ended
    pi.states(pressed(Power.OFF, THREE_PM - 60, until=None))
    assert held(house) == {}
    pi.states(pressed(Power.OFF, THREE_PM + 30, until=None))
    assert held(house) == {HALL: ("off", None, "pi")}


def test_a_resume_pressed_on_the_pi_ends_the_holds_it_is_newer_than(house, pi):  # noqa: F811
    house.hold("off", uuid4())
    house.clock.now = THREE_PM + 600
    pi.states(pressed(None, THREE_PM + 60, frames=(LIVING,)))
    assert set(held(house)) == {HALL}


def test_a_press_that_ended_meanwhile_still_ends_the_older_hold(house, pi):  # noqa: F811
    house.hold_lasts("until-resumed")
    house.hold("off", uuid4())
    house.clock.now = SEVEN_AM
    pi.states(pressed(Power.ON, THREE_PM + 60))
    assert held(house) == {}


def test_a_press_is_taken_up_once(house, pi):  # noqa: F811
    press = pressed(Power.OFF, None)
    pi.states(press)
    first = house.holds()
    house.clock.now = THREE_PM + 60
    house.resume(HALL, LIVING)
    house.clock.now = THREE_PM + 120
    pi.states(press)                                        # said again after the Pi's bus started anew
    pi.states(None)
    assert first != [] and held(house) == {}


def test_with_no_time_on_it_a_press_counts_from_now_and_central_works_its_end_out(house, pi):  # noqa: F811
    house.clock.now = THREE_PM + 60
    house.hold("on", uuid4())
    house.clock.now = THREE_PM + 120
    pi.states(pressed(Power.OFF, None))
    assert held(house) == {LIVING: ("off", ELEVEN_PM, "pi"), HALL: ("off", SEVEN_AM, "pi")}


def test_a_pis_fast_clock_wins_nothing_that_is_said_later(house, pi):  # noqa: F811
    pi.states(pressed(Power.OFF, THREE_PM + 86_400, until=None))
    house.clock.now = THREE_PM + 60
    house.hold("on", uuid4())
    assert {kind for _power, _until, kind in held(house).values()} == {"console"}
    house.clock.now = THREE_PM + 120
    pi.states(pressed(Power.OFF, THREE_PM + 90, until=None))
    assert {kind for _power, _until, kind in held(house).values()} == {"pi"}


def test_a_pi_holds_its_own_frames_alone_and_nonsense_is_refused(house, pi):  # noqa: F811
    other = enroll_pi(house.registry, "pi-next-door")
    _bind(house.registry, _frame(house.registry, "attic"), other, "HDMI-A-1")
    pi.states(pressed(Power.OFF, frames=("attic", LIVING, "nowhere")[:2]))
    assert set(held(house)) == {LIVING}
    pi.states(pressed(Power.ON, frames=("nowhere",)))
    pi.states(raw=b'{"power":"off"}')
    assert set(held(house)) == {LIVING}


def test_how_long_a_hold_lasts_is_the_pis_to_know_too(house, pi):  # noqa: F811
    house.hold_lasts("until-resumed")
    assert pi.terms() == PressTerms(hold_lasts="until-resumed", taken=None)


def test_of_two_presses_heard_at_once_the_last_stands(house, pi):  # noqa: F811
    """Neither has a time of its own. Mutation probe: a word must be later than the last to win."""
    pi.states(pressed(Power.OFF, None), pressed(Power.ON, None))
    assert {power for power, _until, _kind in held(house).values()} == {"on"}


def test_a_clock_that_runs_ahead_lengthens_no_hold(house, pi):  # noqa: F811
    pi.states(pressed(Power.OFF, THREE_PM + 86_400, until=ELEVEN_PM + 86_400))
    assert held(house) == {LIVING: ("off", ELEVEN_PM, "pi"), HALL: ("off", SEVEN_AM, "pi")}


def test_the_release_before_can_read_every_hold(house, pi):  # noqa: F811
    """It refuses a hold whose `source` is not 'console', and with it every read of power."""
    pi.states(pressed(Power.OFF))
    with house.registry.db.transaction() as conn:
        assert {row["source"] for row in conn.execute("SELECT source FROM power_holds").fetchall()} == {"console"}


def test_a_console_press_older_than_one_from_the_pi_changes_nothing(house, pi):  # noqa: F811
    """Its clock was read before it waited for the Pi's. Mutation probe: write the hold whatever was said since."""
    pi.states(pressed(Power.OFF))
    house.clock.now = THREE_PM - 1
    assert house.hold("on", uuid4()) == []
    house.resume(LIVING)
    assert {power for power, _until, _kind in held(house).values()} == {"off"}


@pytest.mark.parametrize("command", ["hold", "resume", "delete"])
def test_a_command_here_and_a_press_there_never_wait_for_each_other(house, pi, command):  # noqa: F811
    """With the row of a hold that ended still there, as it is until the next command. The press has said its
    word and waits; the command runs into it; then the press goes on. Mutation probes: clear ended holds before
    `_say_in`; delete the Frame before its word -> a deadlock, which stops Central's worker."""
    db, clock = house.registry.db, house.clock
    house.hold("off", uuid4())
    clock.now = SEVEN_AM + 60
    with ThreadPoolExecutor(1) as pool:
        with db.transaction() as conn:
            assert power_store._say_in(conn, [HALL, LIVING], clock.now, now=clock.now, by="node")
            power = power_store.PgPower(db, times=clock)

            def remove() -> None:
                with db.transaction() as other:
                    power_store.forget_frame_in(other, HALL, by="console")
                    other.execute("DELETE FROM power_holds WHERE frame_id=%s", (HALL,))
            waits = pool.submit({"hold": lambda: power.all_on(uuid4(), by="console"),
                                 "resume": lambda: power.resume_schedule((HALL,), by="console"), "delete": remove}[command])
            _until_blocked_by(db, conn.info.backend_pid)
            power_store._hold_in(conn, uuid4(), Power.OFF, "pi", {HALL: None, LIVING: None}, started_at=clock.now, now=clock.now, by="node")
        waits.result(10)


def _until_blocked_by(db, pid: int) -> None:  # noqa: ANN001
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with db.transaction() as conn:
            if conn.execute("SELECT 1 AS waits FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))", (pid,)).fetchone():
                return
    raise AssertionError("nothing waited for the press")
