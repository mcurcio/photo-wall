"""Probe timing rules for one app run (appliance/apps/probe.py): pure, no thread, no socket."""
from uuid import uuid4

from test_node_boot import environment

from appliance.apps.broker import RunningApp
from appliance.apps.probe import (
    MISS_LIMIT,
    PROBE_PERIOD_MS,
    STARTUP_BUDGET_MS,
    AppRunKey,
    ProbeClock,
)
from contracts.node_protocol import NodeProcessIdentity

T = PROBE_PERIOD_MS
LONG_MS = 36000  # a long unanswered stretch, a whole number of periods (past the old K)
RUN = AppRunKey(uuid4(), 4242, 31751781, 1)


def run_unanswered(clock, start, end, *, late=lambda now: False):
    """Turn every T from start (exclusive) to end (inclusive) with no answer: unanswered, by time."""
    return {now: clock.turn(now, late=late(now)) for now in range(start + T, end + 1, T)}


def test_shipped_constants_are_the_frame_values():
    assert (PROBE_PERIOD_MS, MISS_LIMIT, STARTUP_BUDGET_MS) == (2000, 5, 20000)


def test_run_key_is_taken_from_a_running_app_by_attribute():
    invocation = uuid4()
    running = RunningApp(environment("a"), NodeProcessIdentity(396, 31751781, invocation), 3, uuid4())
    key = AppRunKey.of(running)
    assert key == AppRunKey(invocation, 396, 31751781, 3)
    assert key.document() == {"invocation_id": str(invocation), "pid": 396,
                              "start_ticks": 31751781, "app_epoch": 3}


def test_healthy_run_answered_every_period_is_never_unanswered():
    clock = ProbeClock(RUN, 0)
    for turn in range(1, 60):
        assert clock.turn(turn * T, late=False) is False
        nonce = f"{turn:064x}"
        clock.sent(nonce)
        assert clock.answered(nonce)


def test_stale_nonce_is_not_an_answer():
    clock = ProbeClock(RUN, 0)
    first, second = "a" * 64, "b" * 64
    clock.sent(first)
    assert not clock.answered("c" * 64)  # never sent
    clock.sent(second)
    assert clock.answered(second)
    assert not clock.answered(first)  # older than the answered one
    assert not clock.answered(second)  # already answered
    other = ProbeClock(AppRunKey(uuid4(), 1, 2, 1), 0)
    assert not other.answered(second)  # another run's nonce
    # Stale answers between turns never reset the misses.
    unanswered = {}
    for now in range(STARTUP_BUDGET_MS, STARTUP_BUDGET_MS + LONG_MS, T):
        assert not clock.answered(first)
        assert not clock.answered("d" * 64)
        unanswered[now] = clock.turn(now, late=False)
    # The first turn judges the interval that held the answer; then every turn is a miss.
    assert [now for now, missed in unanswered.items() if not missed] == list(
        range(STARTUP_BUDGET_MS, STARTUP_BUDGET_MS + MISS_LIMIT * T, T))


def test_no_channel_since_launch_is_unanswered_every_period_from_the_startup_budget_on():
    """Issue #125: nothing kills, so a run that never answers only stays unanswered."""
    clock = ProbeClock(RUN, 10000)
    unanswered = run_unanswered(clock, 10000, 10000 + LONG_MS + 6 * T)
    assert all(missed is (now >= 10000 + STARTUP_BUDGET_MS) for now, missed in unanswered.items())


def test_after_k_counted_misses_unanswered_every_period_until_answered():
    clock = ProbeClock(RUN, 0)
    clock.sent("a" * 64)
    assert clock.answered("a" * 64)
    start = STARTUP_BUDGET_MS
    # The first turn after an answer judges the interval that held it: not a miss.
    reported = [clock.turn(start + turn * T, late=False) for turn in range(1, MISS_LIMIT + 5)]
    assert reported == [False] * MISS_LIMIT + [True] * 4
    clock.sent("b" * 64)
    assert clock.answered("b" * 64)
    assert clock.turn(start + 10 * T, late=False) is False


def test_late_intervals_are_not_counted():
    # Every other turn ran late: it takes twice the turns to run out of misses.
    clock = ProbeClock(RUN, -STARTUP_BUDGET_MS)
    unanswered = run_unanswered(clock, 0, LONG_MS, late=lambda now: now % (2 * T) == 0)
    assert min(now for now, missed in unanswered.items() if missed) == (2 * MISS_LIMIT - 1) * T
    late_only = ProbeClock(RUN, 0)
    assert not any(run_unanswered(late_only, 0, 3 * LONG_MS, late=lambda now: True).values())
    # One very late turn (a suspended broker) is not a miss either.
    stalled = ProbeClock(RUN, 0)
    assert stalled.turn(STARTUP_BUDGET_MS + 10 * LONG_MS, late=True) is False
    assert stalled.turn(STARTUP_BUDGET_MS + 10 * LONG_MS + T, late=False) is False
