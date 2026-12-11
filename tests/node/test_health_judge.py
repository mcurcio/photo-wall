"""Health judge: the fault catalogue, construction, the per-Output rules and the card's time. The
Player's statement as codes is tests/node/health/test_player_card.py's."""
import datetime
from types import MappingProxyType
from uuid import uuid4

import pytest
from node.player_statement import statement

from appliance.apps.probe import SHIPPED_TIMING, AppRunKey
from appliance.display_host.overlay.instruction import (
    MAX_TEXT,
    PULSE_DEADLINE_MS,
    OverlayInstruction,
    PresentedReport,
)
from appliance.feed import FeedEvent
from appliance.health import runner
from appliance.health.judge import (
    APP_ABSENT,
    APP_DESCRIPTOR_LIMIT,
    APP_RESOURCE_EXHAUSTED,
    APP_UNRESPONSIVE,
    CARD_PRECEDENCE,
    FRAME_BLACK_CODES,
    MAX_OUTPUTS,
    NO_FRAME_PLACED,
    NOTHING_TO_SHOW,
    RING_CAPACITY,
    SCREEN_NOT_TOLD,
    SOFTWARE_RENDERER,
    HealthJudge,
    OutputVerdict,
    Presented,
    Transition,
    card_time,
    evidence_wall_s,
)
from contracts import node_faults
from contracts.node_faults import FAULTS, FIRST_PHOTO_WINDOW_MS, Fault, catalogue_digest

# The Pi's wall clock read when the judge's boot clock read 0: 2026-10-20 07:17 UTC.
WALL_AT_0 = int(datetime.datetime(2026, 10, 20, 7, 17, tzinfo=datetime.UTC).timestamp() * 1000)
RUN = AppRunKey(uuid4(), 101, 7, 1).document()
NEXT_RUN = AppRunKey(uuid4(), 202, 9, 2).document()


def timing(**overrides):
    values = {"period_ms": SHIPPED_TIMING.period_ms, "miss_limit": SHIPPED_TIMING.miss_limit,
              "startup_ms": SHIPPED_TIMING.startup_ms,
              "pulse_deadline_ms": PULSE_DEADLINE_MS, "catalogue": FAULTS}
    return {**values, **overrides}


def fact(kind, run=RUN, **value):
    return FeedEvent(0, kind, {"run": run, **value}, "node")


def unresponsive(run=RUN):
    return statement("not_responding", run)


def project(judge, now):
    """The judge's instructions at boot ms `now`, the wall clock WALL_AT_0 + now (UTC)."""
    return judge.instructions(now, wall_ms=WALL_AT_0 + now, zone=datetime.UTC)


def states(judge, now):
    return [(condition.code, condition.state) for condition in judge.verdict(now).conditions]


# -- catalogue -----------------------------------------------------------------------------


def test_the_catalogue_has_the_m1_row_the_degraded_rows_and_the_absent_app_row():
    assert dict(FAULTS) == {
        NOTHING_TO_SHOW: Fault(NOTHING_TO_SHOW, True, "Nothing to show on this Frame", 120000, 0),
        SCREEN_NOT_TOLD: Fault(SCREEN_NOT_TOLD, True,
                               "Photos paused — the screen software has not heard from the player", 120000, 0),
        NO_FRAME_PLACED: Fault(NO_FRAME_PLACED, True, "No Frame is placed on this screen", 120000, 0),
        APP_DESCRIPTOR_LIMIT: Fault(
            APP_DESCRIPTOR_LIMIT, True, "Photos paused — the player ran out of open files", 0, 0),
        APP_UNRESPONSIVE: Fault(
            APP_UNRESPONSIVE, True, "Photos paused — the player stopped responding", 0, 0),
        SOFTWARE_RENDERER: Fault(
            SOFTWARE_RENDERER, False, "Photos are drawn without the graphics processor", 0, 0),
        APP_ABSENT: Fault(APP_ABSENT, True, "Photos paused — the player stopped", 0, 0),
        APP_RESOURCE_EXHAUSTED: Fault(
            APP_RESOURCE_EXHAUSTED, False, "The player is running out of open files", 0, 0),
        **{code: Fault(code, True, line, FIRST_PHOTO_WINDOW_MS, 0) for code, line in (
            ("frame_no_plan", "Photos paused — no plan from Central"),
            ("frame_no_time", "Photos paused — no time from Central"),
            ("frame_no_photo", "Photos paused — the photo has not arrived"),
            ("frame_cannot_draw", "Photos paused — the photo could not be drawn"),
            ("frame_not_started", "Photos paused — waiting for Central to start it"),
            ("frame_no_content", "Photos paused — no photo for this Frame"),
            ("frame_no_renderer", "Photos paused — the player could not start drawing"))}}
    with pytest.raises(TypeError):
        FAULTS["other"] = FAULTS[APP_UNRESPONSIVE]


def test_the_catalogue_digest_names_the_rows(monkeypatch):
    digest = catalogue_digest()
    assert len(digest) == 64 and digest == catalogue_digest()
    row = FAULTS[APP_UNRESPONSIVE]
    monkeypatch.setattr(node_faults, "FAULTS", MappingProxyType({APP_UNRESPONSIVE: Fault(
        row.code, row.display_affecting, row.household_line, row.raise_window_ms, 9999)}))
    assert catalogue_digest() != digest


@pytest.mark.parametrize("row", [
    ("App-Unresponsive", True, "line", 1, 1), ("app", 1, "line", 1, 1), ("app", True, "", 1, 1),
    ("app", True, "x" * 97, 1, 1), ("app", True, "line", -1, 1), ("app", True, "line", 1, 1.0),
])
def test_a_malformed_catalogue_row_is_refused(row):
    with pytest.raises(ValueError, match="^fault_catalogue_row$"):
        Fault(*row)


# -- construction ----------------------------------------------------------------------------


def test_the_shipped_judge_builds_from_the_published_constants_with_no_kill_time():
    """Nothing kills (issue #125): the judge takes no K, and the shipped one builds."""
    judge = runner.shipped_judge()
    assert judge.verdict(0).conditions == ()
    assert not hasattr(SHIPPED_TIMING, "kill_after_ms")
    with pytest.raises(TypeError):
        HealthJudge(**timing(), kill_after_ms=35000)


def test_a_catalogue_without_the_code_or_with_a_misnamed_row_is_refused():
    with pytest.raises(ValueError, match="^fault_code_unknown$"):
        HealthJudge(**timing(catalogue={}))
    with pytest.raises(ValueError, match="^fault_catalogue$"):
        HealthJudge(**timing(catalogue={"other": FAULTS[APP_UNRESPONSIVE]}))
    with pytest.raises(ValueError, match="^judge_timing$"):
        HealthJudge(**timing(period_ms=0))


# -- rules ---------------------------------------------------------------------------------


def test_a_healthy_run_has_no_condition():
    judge = HealthJudge(**timing())
    for now in range(0, 60000, 2000):
        judge.observe_player(statement("running", RUN), now)
    assert judge.verdict(60000) == judge.verdict(60000)
    assert judge.verdict(60000).conditions == () and judge.verdict(60000).sequence == 0


def raised_judge():
    judge = HealthJudge(**timing())
    judge.observe_player(unresponsive(), 0)
    assert states(judge, 0) == [(APP_UNRESPONSIVE, "raised")]
    return judge


@pytest.mark.parametrize("event", [
    fact("probe_channel", state="open"), fact("probe_channel", state="closed"),
    fact("app_link_recorded"), fact("relink_sent"),
    fact("app_link_refused", status=409, reason="central_refused"),
    fact("kill_withheld", reason="recovery_armed"),
    fact("app_killed", reason="other", unanswered_ms=1),
    # The removed kill's facts (issue #125) mean nothing to the judge.
    fact("app_killed", reason="unresponsive", unanswered_ms=35000),
    fact("probe_kill_due", unanswered_ms=35000),
    fact("some_future_kind", detail=1),
    # Nor do the facts the broker once wrote for it to judge the Player by (decision 0038).
    fact("app_exited"), fact("probe_unanswered", unanswered_ms=12000, misses=6),
])
def test_other_facts_are_never_a_fault(event):
    judge = HealthJudge(**timing())
    judge.observe(event, 0)
    assert judge.verdict(60000).conditions == () and judge.transitions() == ()


def test_the_transition_ring_is_bounded_and_counts_what_it_drops():
    judge = HealthJudge(**timing())
    for index in range(RING_CAPACITY):  # raised + cleared per round
        judge.observe_player(unresponsive(), 10 * index)
        judge.observe_player(statement("running", RUN), 10 * index + 1)
    assert len(judge.transitions()) == RING_CAPACITY and judge.ring_dropped == RING_CAPACITY
    assert judge.transitions()[-1].sequence == judge.verdict(10 * RING_CAPACITY).sequence
    assert judge.verdict(0).sequence == 2 * RING_CAPACITY


def test_the_judge_clock_never_runs_backwards():
    judge = HealthJudge(**timing())
    judge.observe_player(unresponsive(), 5000)
    assert [condition.age_ms for condition in judge.verdict(0).conditions] == [0]
    with pytest.raises(ValueError, match="^judge_clock$"):
        judge.verdict(1.5)


# -- per Output: the display snapshot, underlay and the overlay projection -----------------

LINE = FAULTS[APP_UNRESPONSIVE].household_line
OFF = ("", "")


def output(name="Virtual-1", run=RUN, *, connected=True, holding=None, power="on", offered=None,
           not_handed_off=None):
    """One entry of Display's `outputs` snapshot (appliance/display_host/runner.py); an admitted
    run holds the Output unless `holding` says otherwise."""
    admitted = None if run is None else {**run, "frame_id": "frame-1"}
    return {"output_id": name, "connected": connected, "admitted": admitted,
            "offered": None if offered is None else {**offered, "frame_id": "frame-1"},
            "holding": run is not None if holding is None else holding,
            "not_handed_off": not_handed_off, "power": power}


def underlays(judge, now):
    return [(o.output, o.underlay, o.codes) for o in judge.verdict(now).outputs]


def cards(judge, now):
    return [(i.output, i.tint, i.lines) for i in project(judge, now)]


def test_each_connected_output_of_the_snapshot_is_live_or_slate_while_healthy():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(), output("HDMI-A-2", None),
                           output("HDMI-A-3", NEXT_RUN, connected=False)], 0)
    assert underlays(judge, 0) == [("HDMI-A-2", "slate", ()), ("Virtual-1", "live", ())]
    assert cards(judge, 0) == [("HDMI-A-2", False, OFF), ("Virtual-1", False, OFF)]


def test_the_admitted_unresponsive_run_is_held_and_every_output_shows_the_code():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(), output("HDMI-A-2", None), output("HDMI-A-3", NEXT_RUN)], 0)
    judge.observe_player(unresponsive(), 0)
    raised = (APP_UNRESPONSIVE,)
    assert underlays(judge, 0) == [("HDMI-A-2", "slate", raised),
                                   ("HDMI-A-3", "live", raised),
                                   ("Virtual-1", "held", raised)]
    assert cards(judge, 0)[-1] == ("Virtual-1", True, (
        f"{LINE} · since 07:17", "app_unresponsive · Output Virtual-1"))
    assert all(tint for _, tint, _ in cards(judge, 0))


def test_after_the_run_is_gone_the_slate_keeps_the_card_until_the_player_is_stated_stopped():
    judge = raised_judge()
    judge.observe_outputs([output()], 0)
    judge.observe_outputs([output(run=None)], 30_001)  # a person's kill -9 of the frozen run
    assert underlays(judge, 30_001) == [("Virtual-1", "slate", (APP_UNRESPONSIVE,))]
    assert cards(judge, 30_001) == [("Virtual-1", True, (
        f"{LINE} · since 07:17", "app_unresponsive · Output Virtual-1"))]
    judge.observe_player(statement("stopped", RUN), 60_000)
    absent = FAULTS[APP_ABSENT].household_line
    assert cards(judge, 60_000) == [("Virtual-1", True, (
        f"{absent} · since 07:18", "app_absent · Output Virtual-1"))]


def test_the_serial_bumps_on_every_change_of_an_outputs_card_and_only_then():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(), output("HDMI-A-2", None)], 0)
    healthy = project(judge, 0)
    assert project(judge, 1) == healthy  # unchanged: same serials
    assert len({i.serial for i in healthy}) == 2
    judge.observe_player(unresponsive(), 2)
    tinted = project(judge, 2)
    assert len(tinted) == 2
    assert all(new.tint and new.serial > max(i.serial for i in healthy) for new in tinted)
    assert project(judge, 600_002) == tinted  # the card's time does not move
    judge.observe_player(statement("starting_up", NEXT_RUN), 600_003)
    cleared = project(judge, 600_003)
    # HDMI-A-2, on with nothing admitted for ten minutes, still has nothing to show.
    assert [(i.tint, i.lines[1]) for i in cleared] == [
        (True, "nothing_to_show · Output HDMI-A-2"), (False, "")]
    assert all(new.serial > max(i.serial for i in tinted) for new in cleared)


def test_an_invalidation_refines_the_snapshot_until_the_next_one():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(), output("HDMI-A-2")], 0)
    invalidated = FeedEvent(9, "SurfaceFact", {"output": {"output_id": "Virtual-1"},
                                               "state": "invalidated"}, "node")
    judge.observe_display(invalidated, 1)
    assert underlays(judge, 1) == [("HDMI-A-2", "live", ()), ("Virtual-1", "slate", ())]
    for other in (FeedEvent(10, "CompositorPresentation", {"fact": {}}, "node"),
                  FeedEvent(11, "SurfaceFact", {"output": {"output_id": "Virtual-1"},
                                                "state": "presented_to_compositor"}, "node"),
                  FeedEvent(12, "SurfaceFact", {"output": {"output_id": "DP-9"},
                                                "state": "invalidated"}, "node")):
        judge.observe_display(other, 2)
    assert underlays(judge, 2) == [("HDMI-A-2", "live", ()), ("Virtual-1", "slate", ())]
    judge.observe_outputs([output(), output("HDMI-A-2")], 3)
    assert underlays(judge, 3) == [("HDMI-A-2", "live", ()), ("Virtual-1", "live", ())]


def test_the_verdict_sequence_bumps_when_an_outputs_verdict_changes():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output()], 0)
    assert judge.verdict(0).sequence == 1
    judge.observe_outputs([output()], 1)  # same verdict
    assert judge.verdict(1).sequence == 1
    judge.observe_outputs([output(run=None)], 2)  # the slate: nothing to show opens pending
    assert judge.verdict(2).sequence == 3 and judge.transitions() == (
        Transition(2, NOTHING_TO_SHOW, {"output": "Virtual-1"}, "pending", "not_held", 2),)


HELD = {"offered": None, "holding": False, "not_handed_off": None, "power": "on"}
UNHELD = {"output_id": "V", "connected": True, "admitted": None}


@pytest.mark.parametrize("snapshot", [
    None, {}, "x", [1], [{"output_id": "", "connected": True, "admitted": None, **HELD}],
    [{"output_id": "V", "admitted": None, **HELD}],
    [{"output_id": "V", "connected": 1, "admitted": None, **HELD}],
    [{"output_id": "V", "connected": True, "admitted": {"pid": 1}, **HELD}],
    [{"output_id": "V", "connected": True, "admitted": {**RUN, "pid": "101"}, **HELD}],
    [{"output_id": "V", "connected": True, "admitted": None, **HELD}] * 2,
    [{"output_id": f"V{index}", "connected": True, "admitted": None, **HELD}
     for index in range(MAX_OUTPUTS + 1)],
    *([{**UNHELD, **{key: value for key, value in HELD.items() if key != missing}}]   # each field missing
      for missing in HELD),
    [{**UNHELD, **HELD, "holding": 0}],
    [{**UNHELD, **HELD, "power": "dim"}],
    [{**UNHELD, **HELD, "offered": {"pid": 1}}],
    [{**UNHELD, **HELD, "not_handed_off": "unplugged"}],
    [{**UNHELD, **HELD, "not_handed_off": ["no_run"]}],
])
def test_a_malformed_snapshot_is_refused_and_changes_nothing(snapshot):
    judge = HealthJudge(**timing())
    judge.observe_outputs([output()], 0)
    with pytest.raises(ValueError, match="^display_snapshot$"):
        judge.observe_outputs(snapshot, 1)
    assert underlays(judge, 1) == [("Virtual-1", "live", ())]


def test_an_output_name_the_health_layer_cannot_carry_is_not_projected():
    judge = raised_judge()
    long = "O" * (MAX_TEXT + 1)
    judge.observe_outputs([output(long), output("Virtual-1")], 0)
    assert [o.output for o in judge.verdict(0).outputs] == [long, "Virtual-1"]
    [instruction] = project(judge, 0)
    assert instruction.output == "Virtual-1"
    assert instruction.lines[1] == "app_unresponsive · Output Virtual-1"


def test_a_presented_serial_is_kept_in_the_ring_once():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output()], 0)
    [instruction] = project(judge, 0)
    assert judge.presented(PresentedReport("Virtual-1", instruction.serial), 5) is True
    assert judge.presented(PresentedReport("Virtual-1", instruction.serial), 6) is False
    assert judge.presented(PresentedReport("Virtual-1", instruction.serial + 1), 6) is False
    assert judge.presented(PresentedReport("HDMI-A-2", instruction.serial), 6) is False
    assert judge.transitions() == (Presented(judge.sequence, "Virtual-1", instruction.serial, 5),)


def test_the_projection_is_displays_instruction_language():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output()], 0)
    [instruction] = project(judge, 0)
    assert isinstance(instruction, OverlayInstruction) and instruction.serial >= 1
    assert isinstance(judge.verdict(0).outputs[0], OutputVerdict)



# -- the card's time: the Pi's own clock -----------------------------------------------------


def test_the_evidence_time_is_the_wall_clock_less_the_boot_clocks_own_interval():
    assert evidence_wall_s(since_ms=1_000, now_ms=61_000, wall_ms=1_700_000_060_500) == 1_700_000_000
    assert evidence_wall_s(since_ms=5, now_ms=5, wall_ms=999) == 0


def test_the_card_time_is_hours_and_minutes_in_the_pis_zone():
    at = int(datetime.datetime(2026, 10, 20, 7, 17, 59, tzinfo=datetime.UTC).timestamp())
    assert card_time(at, datetime.UTC) == "07:17"
    assert card_time(at, datetime.timezone(datetime.timedelta(hours=-7))) == "00:17"


def test_the_card_says_when_its_evidence_began():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output()], 0)
    judge.observe_player(unresponsive(), 120_000)  # 07:19 on the wall clock
    [instruction] = project(judge, 120_000 + 3_600_000)  # an hour later
    assert instruction.lines[0] == f"{LINE} · since 07:19"
    [moved] = judge.instructions(120_000 + 3_600_000,
                                 wall_ms=WALL_AT_0 + 120_000 + 3_600_000,
                                 zone=datetime.timezone(datetime.timedelta(hours=2)))
    assert moved.lines[0] == f"{LINE} · since 09:19" and moved.serial > instruction.serial


# -- issue #123: a Frame showing nothing, and the open-file limit ----------------------------

WINDOW = FAULTS[NOTHING_TO_SHOW].raise_window_ms
NOTHING = FAULTS[NOTHING_TO_SHOW].household_line
LIMIT_LINE = FAULTS[APP_DESCRIPTOR_LIMIT].household_line


def test_the_card_precedence_puts_the_run_causes_before_the_frame_showing_nothing():
    """Every known cause of a dark Output comes before `nothing_to_show`, which only says it is
    dark. Mutation probe: move NOTHING_TO_SHOW ahead of the causes."""
    assert CARD_PRECEDENCE == (APP_ABSENT, APP_UNRESPONSIVE, APP_DESCRIPTOR_LIMIT,
                               *FRAME_BLACK_CODES.values(), NO_FRAME_PLACED, SCREEN_NOT_TOLD,
                               NOTHING_TO_SHOW)
    assert all(FAULTS[code].display_affecting for code in CARD_PRECEDENCE)


@pytest.mark.parametrize(("reason", "code"), [
    (None, NOTHING_TO_SHOW), ("no_frame", NO_FRAME_PLACED), ("no_run", SCREEN_NOT_TOLD)])
def test_an_output_handed_to_no_run_takes_the_cause_display_states(reason, code):
    """Mutation probe: swap the two causes' codes in the judge's map."""
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(run=None, not_handed_off=reason)], 0)
    assert underlays(judge, WINDOW - 1) == [("Virtual-1", "slate", ())]
    assert cards(judge, WINDOW)[0][2][1] == f"{code} · Output Virtual-1"
    assert cards(judge, WINDOW)[0][2][0].startswith(FAULTS[code].household_line + " · since ")


def test_a_changed_cause_keeps_the_dark_outputs_since_and_takes_the_new_code():
    """Display told its run at last: the Output is offered, and only `nothing_to_show` remains
    until the run draws; held, it clears."""
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(run=None, not_handed_off="no_run")], 0)
    judge.observe_outputs([output(run=None, not_handed_off="no_run")], WINDOW)
    judge.observe_outputs([output(run=None, offered=RUN)], WINDOW + 5)
    verdict = judge.verdict(WINDOW + 5).outputs[0]
    assert (verdict.codes, verdict.card, verdict.card_age_ms) == ((NOTHING_TO_SHOW,), NOTHING_TO_SHOW, WINDOW + 5)
    judge.observe_outputs([output()], WINDOW + 6)
    assert [(t.code, t.state, t.reason) for t in judge.transitions()] == [
        (SCREEN_NOT_TOLD, "pending", "not_held"), (SCREEN_NOT_TOLD, "raised", "window_elapsed"),
        (NOTHING_TO_SHOW, "raised", "cause_changed"), (NOTHING_TO_SHOW, "cleared", "held")]


def test_a_cause_stated_while_pending_raises_after_the_window_from_the_first_evidence():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(run=None)], 0)
    judge.observe_outputs([output(run=None, not_handed_off="no_frame")], WINDOW - 1)
    assert cards(judge, WINDOW - 1)[0][1] is False
    assert cards(judge, WINDOW)[0][2][1] == f"{NO_FRAME_PLACED} · Output Virtual-1"


def test_nothing_to_show_raises_only_after_the_outcome_window():
    """An Output on with nothing admitted: pending (untinted) until the window passes, then the
    tint with the time its evidence began. Mutation probe: raise at once -> tinted at WINDOW - 1."""
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(run=None)], 60_000)  # 07:18
    assert cards(judge, 60_000 + WINDOW - 1) == [("Virtual-1", False, OFF)]
    assert underlays(judge, 60_000 + WINDOW - 1) == [("Virtual-1", "slate", ())]
    assert cards(judge, 60_000 + WINDOW) == [("Virtual-1", True, (
        f"{NOTHING} · since 07:18", "nothing_to_show · Output Virtual-1"))]
    [verdict] = judge.verdict(60_000 + WINDOW + 5).outputs
    assert (verdict.codes, verdict.card, verdict.card_age_ms) == (
        (NOTHING_TO_SHOW,), NOTHING_TO_SHOW, WINDOW + 5)


def test_a_run_that_stops_holding_its_frame_tints_after_the_window_and_clears_when_held_again():
    """The fireplace (2026-10-20): admitted, answering, showing nothing (the shell's `holding`
    false): tinted after the window; a picture plane again clears it at once."""
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(holding=False)], 0)
    judge.observe_outputs([output(holding=False)], WINDOW)
    assert cards(judge, WINDOW)[0][1] is True
    judge.observe_outputs([output(holding=True)], WINDOW + 1)
    assert cards(judge, WINDOW + 1) == [("Virtual-1", False, OFF)]
    assert [(t.code, t.state, t.reason) for t in judge.transitions()] == [
        (NOTHING_TO_SHOW, "pending", "not_held"), (NOTHING_TO_SHOW, "raised", "window_elapsed"),
        (NOTHING_TO_SHOW, "cleared", "held")]


def test_held_again_inside_the_window_withdraws_it_and_the_window_starts_over():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(holding=False)], 0)
    judge.observe_outputs([output()], WINDOW - 1)
    judge.observe_outputs([output(holding=False)], WINDOW)
    assert cards(judge, 2 * WINDOW - 1) == [("Virtual-1", False, OFF)]
    assert cards(judge, 2 * WINDOW)[0][1] is True


@pytest.mark.parametrize("case", [
    pytest.param(output(power="off"), id="night-off"),
    pytest.param(output(run=None, power="off"), id="resting-nothing-admitted"),
    pytest.param(output(holding=True), id="authored-black-a-black-layer-plane"),
    pytest.param(output(holding=True), id="pattern-display-drawing"),
])
def test_dark_on_purpose_and_patterns_give_no_tint(case):
    """Night off and Resting are the power in force off (the display off, or Display's black);
    authored black is the Player's black layer, a picture plane; a pattern or calibration target
    is Display's drawing: none is a Frame showing nothing, however long it lasts."""
    judge = HealthJudge(**timing())
    judge.observe_outputs([case], 0)
    judge.observe_outputs([case], 10 * WINDOW)
    assert cards(judge, 10 * WINDOW) == [("Virtual-1", False, OFF)]
    assert [t.code for t in judge.transitions()] == []


def test_powered_off_or_disconnected_withdraws_or_clears_it():
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(holding=False), output("HDMI-A-2", None)], 0)
    judge.observe_outputs([output(holding=False, power="off"), output("HDMI-A-2", None)], WINDOW - 1)
    judge.observe_outputs([output(holding=False, power="off"),
                           output("HDMI-A-2", None, connected=False)], WINDOW + 1)
    assert cards(judge, WINDOW + 1) == [("Virtual-1", False, OFF)]
    assert [(t.run, t.state, t.reason) for t in judge.transitions()] == [
        ({"output": "Virtual-1"}, "pending", "not_held"), ({"output": "HDMI-A-2"}, "pending", "not_held"),
        ({"output": "Virtual-1"}, "withdrawn", "powered_off"),
        ({"output": "HDMI-A-2"}, "raised", "window_elapsed"),
        ({"output": "HDMI-A-2"}, "cleared", "disconnected")]


def test_out_of_open_files_tints_at_once_and_low_on_them_does_not():
    """Low on open files is degraded: shown in the codes, never the tint; out of them it tints at
    once. Mutation probe: app_descriptor_limit not display-affecting -> no tint at the limit."""
    judge = HealthJudge(**timing())
    judge.observe_outputs([output()], 0)
    judge.observe_player(statement("running", RUN, "low_on_open_files"), 60_000)
    assert underlays(judge, 60_000) == [("Virtual-1", "live", (APP_RESOURCE_EXHAUSTED,))]
    assert cards(judge, 60_000) == [("Virtual-1", False, OFF)]
    judge.observe_player(statement("running", RUN, "low_on_open_files", "out_of_open_files"), 120_000)  # 07:19
    assert underlays(judge, 120_000) == [
        ("Virtual-1", "live", (APP_DESCRIPTOR_LIMIT, APP_RESOURCE_EXHAUSTED))]
    assert cards(judge, 120_000) == [("Virtual-1", True, (
        f"{LIMIT_LINE} · since 07:19", "app_descriptor_limit · Output Virtual-1"))]


def test_a_run_cause_comes_before_the_limit_and_the_frame_showing_nothing():
    """A frozen run at its limit whose Frame shows nothing: the card is app_unresponsive (first by
    CARD_PRECEDENCE), its time when that evidence began."""
    judge = HealthJudge(**timing())
    judge.observe_outputs([output(holding=False)], 0)
    judge.observe_player(statement("running", RUN, "low_on_open_files", "out_of_open_files"), 1000)
    judge.observe_player(statement("not_responding", RUN, "low_on_open_files", "out_of_open_files"), 60_000)
    judge.observe_outputs([output(holding=False)], WINDOW)
    [verdict] = judge.verdict(WINDOW).outputs
    assert verdict.codes == (APP_DESCRIPTOR_LIMIT, APP_RESOURCE_EXHAUSTED, APP_UNRESPONSIVE,
                             NOTHING_TO_SHOW)
    assert (verdict.card, verdict.card_age_ms) == (APP_UNRESPONSIVE, WINDOW - 60_000)
    assert cards(judge, WINDOW)[0][2][0] == f"{LINE} · since 07:18"
