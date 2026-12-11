"""The Player's statement on the card: the judge maps each word and note to its catalogue code and
judges nothing about the Player (decision 0038; `appliance.kernel.app_facts` PLAYER_STATED). What the
words mean and their windows are tests/node/apps/test_player_state.py's."""
from uuid import uuid4

import pytest
from node.player_statement import statement

from appliance.apps.probe import AppRunKey
from appliance.feed import FeedEvent
from appliance.health import runner
from appliance.health.judge import (
    APP_ABSENT,
    APP_DESCRIPTOR_LIMIT,
    APP_RESOURCE_EXHAUSTED,
    APP_UNRESPONSIVE,
    SOFTWARE_RENDERER,
    HealthJudge,
)
from appliance.kernel.app_facts import PLAYER_STATED, player_stated
from contracts.layers import PlayerNote, PlayerWord
from contracts.node_faults import FAULTS

RUN = AppRunKey(uuid4(), 101, 7, 1).document()
NEXT_RUN = AppRunKey(uuid4(), 202, 9, 2).document()
CODES = {PlayerWord.STOPPED: APP_ABSENT, PlayerWord.NOT_RESPONDING: APP_UNRESPONSIVE,
         PlayerNote.OUT_OF_OPEN_FILES: APP_DESCRIPTOR_LIMIT, PlayerNote.LOW_ON_OPEN_FILES: APP_RESOURCE_EXHAUSTED,
         PlayerNote.NO_GRAPHICS_PROCESSOR: SOFTWARE_RENDERER}


def wall() -> HealthJudge:
    """The shipped judge, HDMI-A-1 on, the run admitted and holding it."""
    subject = runner.shipped_judge()
    subject.observe_outputs([{"output_id": "HDMI-A-1", "connected": True, "admitted": RUN, "offered": RUN,
                              "holding": True, "not_handed_off": None, "power": "on"}], 0)
    return subject


def raised(subject, now):
    conditions = subject.verdict(now).conditions
    assert {condition.state for condition in conditions} <= {"raised"}    # nothing about the Player is pending
    return [condition.code for condition in conditions]


def card(subject, now):
    (instruction,) = subject.instructions(now, wall_ms=now)
    return instruction.lines if instruction.tint else None


@pytest.mark.parametrize("word", PlayerWord)
def test_each_word_shows_its_card_at_once_or_none(word):
    """Mutation probe: swap the two words' codes in the judge's map."""
    subject = wall()
    subject.observe_player(statement(word.value, None if word is PlayerWord.STOPPED else RUN), 60_000)
    code = CODES.get(word)
    assert raised(subject, 60_000) == ([] if code is None else [code])
    assert card(subject, 60_000) == (None if code is None else (
        f"{FAULTS[code].household_line} · since 00:01", f"{code} · Output HDMI-A-1"))


@pytest.mark.parametrize("note", PlayerNote)
def test_each_note_shows_its_code_and_only_out_of_open_files_tints(note):
    subject = wall()
    subject.observe_player(statement("running", RUN, note.value), 0)
    code = CODES.get(note)                                   # cannot_draw: the Output's own code says it
    assert raised(subject, 0) == ([] if code is None else [code])
    assert (card(subject, 0) is not None) is (note is PlayerNote.OUT_OF_OPEN_FILES)


def test_a_card_stands_until_the_statement_changes_and_keeps_its_since():
    """Each condition names the run and the moment it was first stated so; another note leaves it, and
    the statement that ends it says what the Player is in now."""
    subject = wall()
    subject.observe_player(statement("not_responding", RUN), 60_000)
    subject.observe_player(statement("not_responding", RUN, "low_on_open_files"), 120_000)
    assert raised(subject, 600_000) == [APP_RESOURCE_EXHAUSTED, APP_UNRESPONSIVE]
    assert card(subject, 600_000)[0].endswith("since 00:01")
    subject.observe_player(statement("starting_up", NEXT_RUN), 600_001)
    assert raised(subject, 600_001) == [] and card(subject, 600_001) is None
    assert [(t.code, t.state, t.reason, t.run) for t in subject.transitions()] == [
        (APP_UNRESPONSIVE, "raised", "not_responding", RUN),
        (APP_RESOURCE_EXHAUSTED, "raised", "low_on_open_files", RUN),
        (APP_UNRESPONSIVE, "cleared", "starting_up", RUN), (APP_RESOURCE_EXHAUSTED, "cleared", "starting_up", RUN)]


def test_a_start_no_launch_named_still_shows_its_card():
    subject = wall()
    subject.observe_player(statement("stopped", None), 0)
    assert raised(subject, 0) == [APP_ABSENT] and card(subject, 0)[1] == "app_absent · Output HDMI-A-1"


@pytest.mark.parametrize("value", [
    None, {}, {**statement("running", RUN), "why": "ended"}, {**statement("running", RUN), "more": "x"},
    {**statement("stopped"), "why": None}, {**statement("stopped"), "why": "tired"}, statement("asleep", RUN), statement("running", RUN, "sleepy"),
    {**statement("stopped"), "run": {"pid": 1}}, {**statement("stopped"), "run": {**RUN, "pid": "1"}},
    {**statement("stopped"), "notes": "cannot_draw"}, *({**statement("stopped", RUN), "since_ms": since}
                                                        for since in (-1, 1.5, True, "0")), statement("running", RUN, "cannot_draw", "cannot_draw")])
def test_what_is_not_a_statement_is_refused(value):
    """The reader checks every page before its cursor moves (test_health_runner.py)."""
    with pytest.raises(ValueError, match="^player_stated$"):
        player_stated(value)


def test_the_statement_is_the_pages_alone():
    subject = wall()
    subject.observe_player(statement("not_responding", RUN), 0)
    subject.observe(FeedEvent(0, PLAYER_STATED, statement("running", RUN), "node"), 1)   # never an event
    assert raised(subject, 1) == [APP_UNRESPONSIVE]


@pytest.mark.parametrize(("word", "code"), [("stopped", APP_ABSENT), ("not_responding", APP_UNRESPONSIVE)])
def test_a_player_dead_or_frozen_before_the_judge_heard_shows_since_then(word, code):
    """Issue #137: a judge that starts again (or reads after a gap) takes the broker's statement, whose
    time is the first: the card is up at once, with the time of the death or the freeze, not the
    read's. Mutation probe: open the condition at the read -> 01:10."""
    subject = wall()
    subject.observe_player(statement(word, RUN, since=3_600_000), 4_200_000)      # since 01:00, read at 01:10
    expected = (f"{FAULTS[code].household_line} · since 01:00", f"{code} · Output HDMI-A-1")
    assert card(subject, 4_200_000) == expected
    subject.observe_player(statement(word, RUN, since=3_600_000), 9_000_000)      # the same again: nothing changes
    assert card(subject, 9_000_000) == expected and len(subject.transitions()) == 1


def test_a_time_later_than_the_judges_now_is_taken_as_now():
    """The broker's time is on the same boot clock, but a read can land a moment before the judge's
    tick has caught up. Mutation probe: take the time as given -> an age below 0."""
    subject = wall()
    subject.observe_player(statement("stopped", RUN, since=10_000), 5_000)
    (condition,) = subject.verdict(5_000).conditions
    assert condition.age_ms == 0


def test_another_run_that_died_too_shows_its_own_time():
    """Two deaths with no read in between: the card names the newest run and when it died."""
    subject = wall()
    subject.observe_player(statement("stopped", RUN, since=3_600_000), 3_605_000)
    subject.observe_player(statement("stopped", NEXT_RUN, since=7_200_000), 7_205_000)
    assert card(subject, 7_205_000)[0].endswith("since 02:00")
    assert subject.verdict(7_205_000).conditions[0].run == NEXT_RUN


def test_a_statement_naming_another_run_ends_the_older_runs_codes():
    """A judge that never read run A's end and then reads a statement of run B drops what A held."""
    subject = wall()
    subject.observe_player(statement("running", RUN, "low_on_open_files", "out_of_open_files"), 0)
    subject.observe_player(statement("starting_up", NEXT_RUN), 1000)
    assert raised(subject, 1000) == []
