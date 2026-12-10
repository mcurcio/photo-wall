"""The judge sees a dead Player (`app_absent`) and one running out of open files
(`app_resource_exhausted`) from the broker's run facts (1b P1b; `appliance.kernel.app_facts`)."""
from uuid import uuid4

from appliance.apps.probe import SHIPPED_TIMING, AppRunKey
from appliance.display_host.overlay.instruction import PULSE_DEADLINE_MS
from appliance.feed import FeedEvent
from appliance.health.judge import (
    APP_ABSENT,
    APP_RESOURCE_EXHAUSTED,
    HealthJudge,
    descriptor_pressure,
)
from appliance.kernel.app_facts import APP_DESCRIPTORS
from contracts.node_faults import FAULTS

RUN = AppRunKey(uuid4(), 101, 7, 1).document()
NEXT_RUN = AppRunKey(uuid4(), 202, 9, 2).document()
RAISE = FAULTS[APP_ABSENT].raise_window_ms  # 5,000 ms
HOLD = FAULTS[APP_RESOURCE_EXHAUSTED].clear_hold_ms  # 60,000 ms


def judge() -> HealthJudge:
    return HealthJudge(period_ms=SHIPPED_TIMING.period_ms, miss_limit=SHIPPED_TIMING.miss_limit,
                       startup_ms=SHIPPED_TIMING.startup_ms,
                       pulse_deadline_ms=PULSE_DEADLINE_MS, catalogue=FAULTS)


def fact(kind, run=RUN, **value):
    return FeedEvent(0, kind, {"run": run, **value}, "node")


def exited(subject, since, now=None, run=RUN):
    """The broker's run state: `run` gone since `since` (read at `now`, by default then)."""
    subject.observe_run({"run": run, "exited_ms": since}, since if now is None else now)


def started(subject, now, run=NEXT_RUN):
    """The broker's run state: `run` started and not gone."""
    subject.observe_run({"run": run, "exited_ms": None}, now)


def descriptors(open_files, run=RUN, soft_limit=1024):
    return fact(APP_DESCRIPTORS, run, open=open_files, soft_limit=soft_limit)


def states(subject, now):
    return [(c.code, c.state) for c in subject.verdict(now).conditions]


def connected(subject, now):
    """HDMI-A-1 on, the run admitted and holding it (a picture plane: it shows something)."""
    subject.observe_outputs([{"output_id": "HDMI-A-1", "connected": True, "admitted": RUN,
                              "offered": RUN, "holding": True, "not_handed_off": None, "power": "on"}], now)


def test_app_exit_raises_app_absent_until_a_new_run_starts():
    subject = judge()
    connected(subject, 0)
    exited(subject, 1000)
    assert states(subject, 1000) == [(APP_ABSENT, "pending")]
    assert [i.tint for i in subject.instructions(1000 + RAISE - 1, wall_ms=1000 + RAISE - 1)] == [False]
    assert states(subject, 1000 + RAISE) == [(APP_ABSENT, "raised")]
    (card,) = subject.instructions(1000 + RAISE, wall_ms=1000 + RAISE)
    assert card.tint and card.lines == ("Photos paused — the player stopped · since 00:00",
                                        f"{APP_ABSENT} · Output HDMI-A-1")
    exited(subject, 1000, 7000)  # the same state again: nothing changes
    assert states(subject, 7000) == [(APP_ABSENT, "raised")]
    started(subject, 8000)
    assert states(subject, 8000) == []
    assert [i.tint for i in subject.instructions(8000, wall_ms=8000)] == [False]
    assert [(t.code, t.state, t.reason) for t in subject.transitions()] == [
        (APP_ABSENT, "pending", "app_exited"), (APP_ABSENT, "raised", "window_elapsed"),
        (APP_ABSENT, "cleared", "started")]


def test_a_run_started_again_inside_the_window_is_never_shown():
    """Display's purposeful Weston restart: the Player exits and starts again within the window."""
    subject = judge()
    connected(subject, 0)
    exited(subject, 1000)
    started(subject, 1000 + RAISE - 1)
    assert states(subject, 1000 + RAISE) == []
    assert [i.tint for i in subject.instructions(1000 + RAISE, wall_ms=1000 + RAISE)] == [False]
    assert [(t.state, t.reason) for t in subject.transitions()] == [
        ("pending", "app_exited"), ("withdrawn", "started")]


def test_a_feed_gap_keeps_a_raised_app_absent():
    subject = judge()
    exited(subject, 0)
    assert states(subject, RAISE) == [(APP_ABSENT, "raised")]
    subject.forget(RAISE + 1)
    assert states(subject, RAISE + 100_000) == [(APP_ABSENT, "raised")]


def test_a_run_gone_before_the_judge_heard_is_absent_since_it_went():
    """Issue #137: a judge that starts again (or reads after a gap) takes the broker's run state,
    whose exit time is the first: past the window it is raised at once, and the card's time is the
    exit's, not the read's. Mutation probe: open the condition at the read -> pending, 01:10."""
    subject = judge()
    connected(subject, 0)
    exited(subject, 3_600_000, 4_200_000)  # gone at 01:00, first heard at 01:10
    assert states(subject, 4_200_000) == [(APP_ABSENT, "raised")]
    (card,) = subject.instructions(4_200_000, wall_ms=4_200_000)
    assert card.lines[0] == "Photos paused — the player stopped · since 01:00"


def test_an_exit_time_later_than_the_judges_now_is_taken_as_now():
    """The broker's exit time is on the same boot clock, but a read can land a moment before the
    judge's tick has caught up: the condition starts no later than now. Mutation probe: take the
    exit time as given -> still pending a whole window after now."""
    subject = judge()
    exited(subject, 10_000, 5_000)
    assert states(subject, 5_000) == [(APP_ABSENT, "pending")]
    assert states(subject, 5_000 + RAISE) == [(APP_ABSENT, "raised")]


def test_a_run_the_broker_finds_current_again_withdraws_a_pending_absence():
    """The broker takes back an exit when the same run is current again: a pending `app_absent`
    for it is withdrawn, a raised one stays pinned (issue #125). Mutation probe: ignore a state
    whose run is not gone -> raised after the window."""
    subject = judge()
    exited(subject, 1000)
    subject.observe_run({"run": RUN, "exited_ms": None}, 2000)
    assert states(subject, 1000 + RAISE) == []
    assert [(t.state, t.reason) for t in subject.transitions()] == [
        ("pending", "app_exited"), ("withdrawn", "running")]
    exited(subject, 10_000)
    assert states(subject, 10_000 + RAISE) == [(APP_ABSENT, "raised")]
    subject.observe_run({"run": RUN, "exited_ms": None}, 20_000)
    assert states(subject, 20_000) == [(APP_ABSENT, "raised")]


def test_a_state_naming_another_run_ends_an_older_runs_open_file_pressure():
    """Issue #137: a judge that never saw run A's exit (it started again, or its read had a gap)
    and then reads a state naming run B drops A's open-file pressure at once. Mutation probe: keep
    another run's pressure when a run starts -> still raised."""
    subject = judge()
    subject.observe(descriptors(950), 0)
    assert states(subject, 0) == [(APP_RESOURCE_EXHAUSTED, "raised")]
    started(subject, 1000)
    assert states(subject, 1000) == []
    assert [(t.code, t.state, t.reason) for t in subject.transitions()][-1] == (
        APP_RESOURCE_EXHAUSTED, "cleared", "run_changed")


def test_descriptor_pressure_raises_and_clears_resource_exhausted():
    subject = judge()
    connected(subject, 0)
    subject.observe(descriptors(819), 0)  # 79.98 % of 1,024
    assert states(subject, 0) == []
    subject.observe(descriptors(820), 1000)  # 80.08 %: raised at once
    assert states(subject, 1000) == [(APP_RESOURCE_EXHAUSTED, "raised")]
    (card,) = subject.instructions(1000, wall_ms=1000)
    assert not card.tint  # degraded: content still shows
    subject.observe(descriptors(500), 2000)  # relief starts the clear hold
    subject.observe(descriptors(900), 2000 + HOLD - 1)  # pressure again: the hold restarts
    subject.observe(descriptors(500), 3000 + HOLD)
    assert states(subject, 3000 + 2 * HOLD - 1) == [(APP_RESOURCE_EXHAUSTED, "raised")]
    assert states(subject, 3000 + 2 * HOLD) == []
    assert [(t.state, t.reason) for t in subject.transitions()] == [
        ("raised", "descriptor_pressure"), ("cleared", "descriptor_relief")]
    # Another raise clears with its run's exit; another run's samples never touch it.
    subject.observe(descriptors(950), 200_000)  # under pressure, short of the limit
    subject.observe(descriptors(10, NEXT_RUN), 200_001)
    assert states(subject, 200_000 + 2 * HOLD) == [(APP_RESOURCE_EXHAUSTED, "raised")]
    exited(subject, 400_000)
    assert states(subject, 400_000) == [(APP_ABSENT, "pending")]
    assert [(t.code, t.state, t.reason) for t in subject.transitions()][-1] == (
        APP_RESOURCE_EXHAUSTED, "cleared", "run_changed")


def test_exactly_the_pressure_share_is_pressure():
    """80 % of 1,024 is not a whole count; at a limit of 1,000, 800 is exactly the share."""
    assert descriptor_pressure(800, 1000) and not descriptor_pressure(799, 1000)
    subject = judge()
    subject.observe(descriptors(800, soft_limit=1000), 0)
    assert states(subject, 0) == [(APP_RESOURCE_EXHAUSTED, "raised")]


def test_a_malformed_descriptor_fact_is_ignored():
    subject = judge()
    for value in ({"open": "900", "soft_limit": 1024}, {"open": 900, "soft_limit": 0},
                  {"open": -1, "soft_limit": 1024}, {"open": 900}):
        subject.observe(FeedEvent(0, APP_DESCRIPTORS, {"run": RUN, **value}, "node"), 0)
    assert states(subject, 0) == []
