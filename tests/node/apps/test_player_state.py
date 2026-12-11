"""The Player's word and notes (appliance/apps/player_state.py `PlayerJudge`): every row of the word
table and every window, pure. The judge's driver is the broker's loop (test_app_restart.py); the
statement on a real bus is tests/integration/test_node_bus_apps.py's.

Mutation probes (each run, each failing a test here):
- drop the pin on Not responding (an answer clears `not_responding`) ->
  test_a_run_that_answers_too_late_stays_not_responding;
- state Stopped without the window -> test_a_run_gone_is_stopped_only_after_the_window;
- drop the found run's Can't tell -> test_a_found_run_reads_cant_tell_until_it_answers;
- state a note after its run ended -> test_notes_go_with_their_run;
- judge a run Display's restart took as any gone run -> test_a_run_displays_own_restart_took_is_starting_up_however_long_it_takes.
"""
from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from appliance.apps.broker import ColdStart, EffectRecord, Restart
from appliance.apps.player_state import (
    DESCRIPTOR_CLEAR_MS,
    DESCRIPTOR_LIMIT_HEADROOM,
    ENDED_WINDOW_MS,
    UNANSWERED_WINDOW_MS,
    Answered,
    CannotDraw,
    KeptRun,
    NotDrawn,
    PlayerJudge,
    RendererNamed,
    Unanswered,
    descriptor_at_limit,
    descriptor_pressure,
    run_id,
    software_renderer,
)
from appliance.apps.probe import UNSEEN_INVOCATION, AppRunKey
from contracts.app_environment import AppEnvironmentRefV2
from contracts.layers import PlayerNote, PlayerRestartStep, PlayerStopped, PlayerWord
from contracts.node_output import encode_set_time
from contracts.node_player import LastRestart, PlayerState
from contracts.since_clock import SinceClock

BOOT = UUID("6f1c2a5e-0d3b-4f0e-9a51-2b7c8d9e0f10")
VERSION = "0.60.0-1"
ASK, NEXT_ASK = "0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e0001", "0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e0002"
ONE, TWO, THREE = (AppRunKey(uuid4(), 400 + epoch, 9000 + epoch, epoch) for epoch in (1, 2, 3))
ENVIRONMENT = AppEnvironmentRefV2("a" * 64, 100, "b" * 64, "player", "1.0", "arm64",
                                  "c" * 64, "d" * 64, "/usr/bin/player", "base", "gfx", "plugin")


WALL = 1_791_842_400_000       # 2026-10-12T22:00:00Z when the running clock reads 0


def at(now_ms: int) -> str:
    """A moment of the running clock as the statement words it."""
    return encode_set_time((WALL + now_ms) // 1000)


def record(phase: str, restart: Restart | None = None) -> EffectRecord:
    return EffectRecord(ColdStart(uuid4(), BOOT, uuid4(), ENVIRONMENT), phase, restart=restart)


RUNNING = record("running")


def judge(*, found: AppRunKey | None = None, restart: Restart | None = None, kept: KeptRun | None = None,
          could_not_start: bool = False) -> PlayerJudge:
    return PlayerJudge(boot=BOOT, version=VERSION, found=found, restart=restart, kept=kept,
                       could_not_start=could_not_start, clock=SinceClock(running_ms=lambda: 0, wall_ms=lambda: WALL))


def up(subject: PlayerJudge, run: AppRunKey, now: int, what: EffectRecord = RUNNING) -> None:
    subject.turn(launched=run, current=run, record=what, now_ms=now)


def gone(subject: PlayerJudge, run: AppRunKey | None, now: int, what: EffectRecord = RUNNING) -> None:
    subject.turn(launched=run, current=None, record=what, now_ms=now)


def running(run: AppRunKey = ONE, now: int = 0) -> PlayerJudge:
    subject = judge()
    up(subject, run, now)
    subject.heard(Answered(run), now)
    assert subject.state(now).state is PlayerWord.RUNNING
    return subject


def said(subject: PlayerJudge, now: int) -> tuple[PlayerWord, str | None]:
    stated = subject.state(now)
    return stated.state, stated.run


# -- the word ----------------------------------------------------------------------------------


def test_the_boot_reads_starting_up_until_the_first_answer():
    subject = judge()
    assert subject.state(0) == PlayerState(state=PlayerWord.STARTING_UP, boot=str(BOOT), run=None, version=VERSION,
                                           notes=(), last_restart=None)
    assert subject.last_run is None
    up(subject, ONE, 100)
    assert said(subject, 100) == (PlayerWord.STARTING_UP, run_id(BOOT, ONE)) == (PlayerWord.STARTING_UP, f"{BOOT}.1")
    subject.heard(Answered(ONE), 900)
    assert said(subject, 900) == (PlayerWord.RUNNING, f"{BOOT}.1")


def test_a_run_gone_is_stopped_only_after_the_window():
    """Within the window the last statement stands."""
    subject = running()
    gone(subject, ONE, 1000)
    assert said(subject, 1000 + ENDED_WINDOW_MS - 1) == (PlayerWord.RUNNING, f"{BOOT}.1")
    assert said(subject, 1000 + ENDED_WINDOW_MS) == (PlayerWord.STOPPED, None)
    assert subject.last_run == ONE                             # the card still names it
    relaunched = running()
    gone(relaunched, ONE, 1000)
    up(relaunched, TWO, 1000 + ENDED_WINDOW_MS - 1)
    assert said(relaunched, 1000 + ENDED_WINDOW_MS + 1) == (PlayerWord.STARTING_UP, f"{BOOT}.2")
    up(relaunched, TWO, 1000 + 3 * ENDED_WINDOW_MS)
    assert said(relaunched, 1000 + 3 * ENDED_WINDOW_MS)[0] is PlayerWord.STARTING_UP


def test_a_run_displays_own_restart_took_is_starting_up_however_long_it_takes():
    """On a display not set to Automatic, Weston restarts once after a start and the Player with it
    (the test Node, 2026-12-10: 5.5 s read Stopped). Nothing failed, so it is never Stopped; if that
    Weston never comes, it is, since its run went."""
    subject = running()
    for now in (1000, 1000 + 4 * ENDED_WINDOW_MS):
        subject.turn(launched=ONE, current=None, record=record("exited"), now_ms=now, display_restarting=True)
        assert said(subject, now) == (PlayerWord.STARTING_UP, None) and subject.since_ms is None
    up(subject, TWO, 30_000)
    assert said(subject, 30_000) == (PlayerWord.STARTING_UP, f"{BOOT}.2")
    given_up = running()
    given_up.turn(launched=ONE, current=None, record=record("exited"), now_ms=1000, display_restarting=True)
    gone(given_up, ONE, 60_000, record("exited"))
    assert said(given_up, 60_000) == (PlayerWord.STOPPED, None) and given_up.since_ms == 1000


@pytest.mark.parametrize("given_up_after", [1000, 2000])
def test_a_display_restart_given_up_soon_after_the_run_went_reads_stopped_at_once(given_up_after):
    """Display restarted Weston and took the run, then gave the new start up: nothing is to come, so the
    window of a run that only might come back is not waited out. Mutation probe: drop `given_up` -> it
    says Running again in between."""
    subject, stated = running(), []
    for now in range(1000, 8001, 500):
        subject.turn(launched=ONE, current=None, record=record("exited"), now_ms=now,
                     display_restarting=now < 1000 + given_up_after)
        said = subject.state(now)
        if not stated or stated[-1] != said:
            stated.append(said)
    assert [(said.state, said.wrong_since) for said in stated] == [
        (PlayerWord.STARTING_UP, None), (PlayerWord.STOPPED, at(1000))]
    assert stated[-1].why_stopped is PlayerStopped.ENDED


def test_a_display_restart_that_ends_with_a_new_run_is_never_stopped():
    """Its new run died before the turn that sees it: that run's own window runs. Mutation probe: take a
    launch of another epoch as given up -> Stopped at once."""
    subject = running()
    subject.turn(launched=ONE, current=None, record=record("exited"), now_ms=1000, display_restarting=True)
    gone(subject, TWO, 2000)
    assert said(subject, 2000) == (PlayerWord.STARTING_UP, f"{BOOT}.2")
    assert said(subject, 2000 + ENDED_WINDOW_MS)[0] is PlayerWord.STOPPED


# -- since when, and what is not drawn ----------------------------------------------------------


def test_every_fault_is_stated_with_the_time_it_began_and_the_earliest_of_two():
    """Mutation probe: state the newest of two -> the run out of files at 0 reads since its silence."""
    subject = running()
    assert subject.state(0).wrong_since is None
    subject.descriptors(ONE, 820, 1024, 500)
    assert subject.state(500).wrong_since is None                  # low is no fault
    subject.descriptors(ONE, 1024, 1024, 1000)
    subject.descriptors(ONE, 1024, 1024, 9000)
    assert subject.state(9000).wrong_since == at(1000)             # the first sample at the limit
    subject.heard(Unanswered(ONE), 20_000)
    late = subject.state(20_000 + UNANSWERED_WINDOW_MS)
    assert (late.state, late.wrong_since) == (PlayerWord.NOT_RESPONDING, at(1000))
    again = judge(found=ONE, kept=subject.kept)
    assert again.state(600_000).wrong_since == at(1000)
    gone(again, ONE, 600_000)
    assert again.state(600_000 + ENDED_WINDOW_MS).wrong_since == at(600_000)    # that run is over


def test_what_a_run_does_not_draw_is_its_newest_word_while_it_runs_and_the_player_is_running():
    """Mutation probe: keep a dead run's reasons (drop the `gone_ms` and word checks) -> the last three fail."""
    first, second = ({"output": "HDMI-A-1", "reason": "no_plan", "since_ms": 7},), ({
        "output": "HDMI-A-2", "reason": "no_time", "since_ms": 9},)
    subject = running()
    subject.heard(NotDrawn(ONE, first), 10)
    assert subject.frames == first
    subject.heard(NotDrawn(ONE, second), 20)
    subject.heard(NotDrawn(TWO, first), 20)                        # another run's word is not this one's
    assert subject.frames == second
    ended, silent, replaced = running(), running(), running()
    for player in (ended, silent, replaced):
        player.heard(NotDrawn(ONE, first), 10)
    gone(ended, ONE, 1000)
    assert ended.frames == ()                                      # at once, inside the window
    silent.heard(Unanswered(ONE), 1000)
    assert silent.frames == first
    silent.state(1000 + UNANSWERED_WINDOW_MS)
    assert silent.frames == ()
    up(replaced, TWO, 1000)
    replaced.heard(Answered(TWO), 1100)
    assert replaced.frames == ()


def test_a_failed_start_is_stopped_at_once():
    subject = judge()
    gone(subject, None, 0, record("effect_unknown"))
    assert said(subject, 0) == (PlayerWord.STOPPED, None)
    unseen = AppRunKey(UNSEEN_INVOCATION, 0, 0, 1)
    gone(subject, unseen, 1, record("effect_unknown"))
    assert said(subject, 1) == (PlayerWord.STOPPED, None) and subject.last_run == unseen


def test_a_stopped_player_says_why_and_any_other_says_nothing():
    """Mutation probe: state `ended` for every stop -> the failed start and the failed preparation fail."""
    subject = running()
    assert subject.state(0).why_stopped is None
    gone(subject, ONE, 0)
    assert subject.state(ENDED_WINDOW_MS).why_stopped is PlayerStopped.ENDED
    gone(subject, TWO, 6000, record("effect_unknown"))
    assert subject.state(6000).why_stopped is PlayerStopped.COULD_NOT_START
    # A broker that starts again says the same from the journal, before its first turn.
    again = judge(found=TWO, kept=subject.kept, could_not_start=True)
    assert again.state(6000 + ENDED_WINDOW_MS).why_stopped is PlayerStopped.COULD_NOT_START


def test_a_player_never_prepared_is_stopped_until_a_launch_names_a_run():
    subject = judge()
    subject.not_prepared(0)
    for now in (0, 100):
        subject.turn(launched=None, current=None, record=None, now_ms=now)
        stated = subject.state(now)
        assert (stated.state, stated.why_stopped) == (PlayerWord.STOPPED, PlayerStopped.NOT_PREPARED)
        assert (subject.since_ms, stated.wrong_since) == (0, at(0))     # since the Node's start was told
    up(subject, ONE, 200)                                      # the preparation was run again by hand
    assert said(subject, 200) == (PlayerWord.STARTING_UP, f"{BOOT}.1")


def test_missed_probes_read_not_responding_only_after_the_window():
    subject = running()
    subject.heard(Unanswered(ONE), 1000)
    subject.heard(Unanswered(ONE), 3000)                       # repeated: the window began at the first
    assert said(subject, 1000 + UNANSWERED_WINDOW_MS - 1) == (PlayerWord.RUNNING, f"{BOOT}.1")
    assert said(subject, 1000 + UNANSWERED_WINDOW_MS) == (PlayerWord.NOT_RESPONDING, f"{BOOT}.1")
    recovered = running()
    recovered.heard(Unanswered(ONE), 1000)
    recovered.heard(Answered(ONE), 1000 + UNANSWERED_WINDOW_MS - 1)
    assert said(recovered, 1000 + 2 * UNANSWERED_WINDOW_MS)[0] is PlayerWord.RUNNING


def test_a_run_that_answers_too_late_stays_not_responding():
    """Pinned to the run: an answer after the window changes nothing, only a new run does. The
    window is judged before the answer, so no statement in between is needed to pin it."""
    subject = running()
    subject.heard(Unanswered(ONE), 1000)
    subject.heard(Answered(ONE), 1000 + UNANSWERED_WINDOW_MS)
    for now in (1000 + UNANSWERED_WINDOW_MS, 60_000):
        subject.heard(Answered(ONE), now)
        up(subject, ONE, now)
        assert said(subject, now) == (PlayerWord.NOT_RESPONDING, f"{BOOT}.1")
    up(subject, TWO, 61_000)
    assert said(subject, 61_000) == (PlayerWord.STARTING_UP, f"{BOOT}.2")


def test_a_new_run_that_never_answers_ends_not_responding_and_one_that_dies_stopped():
    """Starting up is until the first answer, never for ever."""
    silent = judge()
    up(silent, ONE, 0)
    silent.heard(Unanswered(ONE), 20_000)
    assert said(silent, 20_000)[0] is PlayerWord.STARTING_UP
    assert said(silent, 20_000 + UNANSWERED_WINDOW_MS)[0] is PlayerWord.NOT_RESPONDING
    dead = judge()
    up(dead, ONE, 0)
    gone(dead, ONE, 100)
    assert said(dead, 100)[0] is PlayerWord.STARTING_UP
    assert said(dead, 100 + ENDED_WINDOW_MS)[0] is PlayerWord.STOPPED


def test_a_found_run_reads_cant_tell_until_it_answers():
    """The broker started again and found the run: nobody spoke for it, so it is not Running yet."""
    subject = judge(found=ONE)
    assert said(subject, 0) == (PlayerWord.CANT_TELL, f"{BOOT}.1")
    up(subject, ONE, 100)
    assert said(subject, 100) == (PlayerWord.CANT_TELL, f"{BOOT}.1")
    subject.heard(Answered(ONE), 200)
    assert said(subject, 200) == (PlayerWord.RUNNING, f"{BOOT}.1")
    frozen = judge(found=ONE)
    up(frozen, ONE, 0)
    frozen.heard(Unanswered(ONE), 20_000)
    assert said(frozen, 20_000)[0] is PlayerWord.CANT_TELL      # missed, the window not over
    assert said(frozen, 20_000 + UNANSWERED_WINDOW_MS)[0] is PlayerWord.NOT_RESPONDING
    dead = judge(found=ONE)
    gone(dead, ONE, 0, record("down"))
    assert said(dead, ENDED_WINDOW_MS) == (PlayerWord.STOPPED, None)


# -- what the next broker goes on from (issue #137) ---------------------------------------------


def test_a_broker_started_again_over_a_dead_player_states_it_stopped_at_once_since_it_died():
    """No window is waited again, even while the broker cannot observe the app yet. Mutation probe:
    ignore `kept` -> Can't tell."""
    dead = running()
    gone(dead, ONE, 1000)
    assert dead.kept == KeptRun(ONE, gone_ms=1000) and dead.since_ms is None    # inside the window
    assert said(dead, 1000 + ENDED_WINDOW_MS)[0] is PlayerWord.STOPPED and dead.since_ms == 1000
    again = judge(found=AppRunKey(UNSEEN_INVOCATION, 0, 0, ONE.app_epoch), kept=dead.kept)
    assert said(again, 600_000) == (PlayerWord.STOPPED, None)
    assert (again.since_ms, again.last_run) == (1000, ONE)                      # named as it was seen
    gone(again, ONE, 600_100, record("down"))
    assert said(again, 600_100) == (PlayerWord.STOPPED, None) and again.kept == dead.kept


def test_a_broker_started_again_over_a_frozen_player_keeps_it_not_responding():
    """Pinned to the run across the broker's own restart too: the probes' budget is not waited
    again, and a late answer changes nothing; only another run does. Mutation probe: keep no
    `unanswered_ms` -> Can't tell."""
    frozen = running()
    frozen.heard(Unanswered(ONE), 1000)
    assert frozen.kept == KeptRun(ONE)                          # inside the window: an answer still counts
    assert said(frozen, 1000 + UNANSWERED_WINDOW_MS)[0] is PlayerWord.NOT_RESPONDING
    frozen.heard(Answered(ONE), 8000)
    assert frozen.since_ms == 1000 and frozen.kept == KeptRun(ONE, unanswered_ms=1000)
    again = judge(found=ONE, kept=frozen.kept)
    for now in (600_000, 700_000):
        assert said(again, now) == (PlayerWord.NOT_RESPONDING, f"{BOOT}.1") and again.since_ms == 1000
        up(again, ONE, now)
        again.heard(Answered(ONE), now)
    up(again, TWO, 800_000)
    assert said(again, 800_000)[0] is PlayerWord.STARTING_UP and again.since_ms is None
    assert again.kept == KeptRun(TWO)


def test_a_run_out_of_open_files_stays_so_across_a_broker_restart():
    """The note is pinned to its run; a sample below the limit does not end it."""
    full = running()
    full.descriptors(ONE, 1024, 1024, 0)
    again = judge(found=ONE, kept=full.kept)
    up(again, ONE, 1000)
    again.descriptors(ONE, 10, 1024, 1000)
    assert again.state(1000).notes == (PlayerNote.OUT_OF_OPEN_FILES,)


def test_what_was_kept_of_another_run_is_over():
    again = judge(found=TWO, kept=KeptRun(ONE, gone_ms=0, unanswered_ms=0, at_limit_ms=0))
    assert said(again, 600_000) == (PlayerWord.CANT_TELL, f"{BOOT}.2")
    assert again.kept == KeptRun(TWO) and again.state(600_000).notes == ()


def test_a_run_found_current_again_takes_its_end_back():
    """One turn that briefly finds no current run, then the same run again: it is not gone, so no
    reader, nor a broker that starts again, is told it is. Mutation probe: keep `gone_ms` while the
    run is current -> Stopped."""
    subject = running()
    gone(subject, ONE, 1000)
    up(subject, ONE, 2000)
    assert subject.kept == KeptRun(ONE)
    assert said(subject, 1000 + 2 * ENDED_WINDOW_MS)[0] is PlayerWord.RUNNING


def test_a_fact_about_another_run_changes_nothing():
    subject = running(TWO)
    for fact in (Unanswered(ONE), RendererNamed(ONE, "llvmpipe"), CannotDraw(ONE, True)):
        subject.heard(fact, 100)
    subject.descriptors(ONE, 1024, 1024, 100)
    stated = subject.state(100_000)
    assert (stated.state, stated.notes) == (PlayerWord.RUNNING, ())
    fresh = judge()
    fresh.heard(Answered(ONE), 0)                              # before any launch
    assert said(fresh, 0) == (PlayerWord.STARTING_UP, None)


def test_two_names_of_one_launch_are_one_run():
    """The launch's epoch alone (a record the driver wrote before it saw the spawn) and the run a
    turn saw are one run: what is known of it is kept, and the card names the seen one."""
    unseen = AppRunKey(UNSEEN_INVOCATION, 0, 0, ONE.app_epoch)
    subject = running()
    gone(subject, unseen, 1000)
    assert subject.last_run == ONE and said(subject, 1000)[0] is PlayerWord.RUNNING
    late = judge()
    gone(late, unseen, 0)
    up(late, ONE, 100)
    assert late.last_run == ONE


# -- a person's Restart ------------------------------------------------------------------------


def restarting(subject: PlayerJudge, start: int, *, end: str = "app_started") -> list[PlayerState]:
    """What is stated at each step of one restart of ONE, whose new run is TWO."""
    stated = []
    up(subject, ONE, start, record("stopping", Restart(ASK, "stopping")))
    stated.append(subject.state(start))
    gone(subject, ONE, start + 20_000, record("stopping", Restart(ASK, "stopping")))   # a slow stop
    stated.append(subject.state(start + 40_000))
    gone(subject, ONE, start + 40_100, record("intent_start", Restart(ASK, "app_stopped")))
    stated.append(subject.state(start + 40_100))
    if end == "app_started":
        up(subject, TWO, start + 40_200, record("running", Restart(ASK, end)))
    else:
        gone(subject, TWO, start + 40_200, record("effect_unknown", Restart(ASK, end)))
    stated.append(subject.state(start + 40_200))
    return stated


def test_a_restart_states_the_stop_and_the_new_run_and_never_stopped():
    """`stopping` changes nothing, however long the stop takes; the stop done is Starting up with no
    run; the start names the new run, which is Running once it answers."""
    subject = running()
    asked, waiting, between, started = restarting(subject, 1000)
    assert asked == waiting and (asked.state, asked.run, asked.last_restart) == (PlayerWord.RUNNING, f"{BOOT}.1", None)
    assert (between.state, between.run, between.last_restart) == (
        PlayerWord.STARTING_UP, None, LastRestart(request_id=ASK, step=PlayerRestartStep.STOPPED, new_run=None))
    new = LastRestart(request_id=ASK, step=PlayerRestartStep.STARTED, new_run=f"{BOOT}.2")
    assert (started.state, started.run, started.last_restart) == (PlayerWord.STARTING_UP, f"{BOOT}.2", new)
    subject.heard(Answered(TWO), 42_000)
    stated = subject.state(42_000)
    assert (stated.state, stated.run, stated.last_restart) == (PlayerWord.RUNNING, f"{BOOT}.2", new)
    up(subject, THREE, 50_000, record("running", Restart(ASK, "app_started")))   # Display's own restart later
    assert subject.state(50_000).last_restart == new            # the ask's run, not the newest


def test_a_restart_that_cannot_start_is_stopped_and_says_so():
    *_, ended = restarting(running(), 1000, end="not_started")
    assert (ended.state, ended.run) == (PlayerWord.STOPPED, None)
    assert ended.last_restart == LastRestart(request_id=ASK, step=PlayerRestartStep.COULD_NOT_START, new_run=None)


def test_a_restart_that_cannot_stop_leaves_the_run_as_it_was():
    subject = running()
    up(subject, ONE, 1000, record("running", Restart(ASK, "not_stopped")))
    stated = subject.state(1000)
    assert (stated.state, stated.run, stated.last_restart.step) == (
        PlayerWord.RUNNING, f"{BOOT}.1", PlayerRestartStep.COULD_NOT_STOP)


def test_a_restart_of_a_stopped_player_reads_stopped_until_its_stop_is_done():
    subject = running()
    gone(subject, ONE, 0)
    assert said(subject, ENDED_WINDOW_MS)[0] is PlayerWord.STOPPED
    _, waiting, between, started = restarting_from_stopped(subject, 10_000)
    assert waiting.state is PlayerWord.STOPPED
    assert (between.state, started.state) == (PlayerWord.STARTING_UP, PlayerWord.STARTING_UP)


def restarting_from_stopped(subject, start):
    stated = [subject.state(start)]
    for now, what, current in ((start + 100, record("stopping", Restart(ASK, "stopping")), None),
                               (start + 200, record("intent_start", Restart(ASK, "app_stopped")), None),
                               (start + 300, record("running", Restart(ASK, "app_started")), TWO)):
        subject.turn(launched=current or ONE, current=current, record=what, now_ms=now)
        stated.append(subject.state(now))
    return stated


def test_a_broker_started_again_repeats_the_journals_restart():
    subject = judge(found=TWO, restart=Restart(ASK, "app_started"))
    assert subject.state(0).last_restart == LastRestart(
        request_id=ASK, step=PlayerRestartStep.STARTED, new_run=f"{BOOT}.2")
    assert judge(found=ONE, restart=Restart(ASK, "stopping")).state(0).last_restart is None


# -- the notes ---------------------------------------------------------------------------------


def test_the_notes_hold_with_their_evidence_in_the_contracts_order():
    subject = running()
    subject.heard(CannotDraw(ONE, True), 0)
    subject.heard(RendererNamed(ONE, "llvmpipe (LLVM 15.0.6, 256 bits)"), 0)
    subject.descriptors(ONE, 1024, 1024, 0)
    assert subject.state(0).notes == tuple(PlayerNote)
    subject.heard(CannotDraw(ONE, False), 1)
    subject.heard(RendererNamed(ONE, "V3D 7.1.10.2"), 1)
    assert subject.state(1).notes == (PlayerNote.LOW_ON_OPEN_FILES, PlayerNote.OUT_OF_OPEN_FILES)


def test_low_on_open_files_ends_after_a_minute_without_pressure_and_out_of_them_never():
    subject = running()
    subject.descriptors(ONE, 820, 1024, 0)
    subject.descriptors(ONE, 100, 1024, 10_000)
    subject.descriptors(ONE, 820, 1024, 20_000)                # pressure again: the minute starts over
    subject.descriptors(ONE, 100, 1024, 30_000)
    subject.descriptors(ONE, 100, 1024, 40_000)
    assert subject.state(30_000 + DESCRIPTOR_CLEAR_MS - 1).notes == (PlayerNote.LOW_ON_OPEN_FILES,)
    assert subject.state(30_000 + DESCRIPTOR_CLEAR_MS).notes == ()
    subject.descriptors(ONE, 1024 - DESCRIPTOR_LIMIT_HEADROOM, 1024, 200_000)
    subject.descriptors(ONE, 100, 1024, 210_000)
    assert subject.state(210_000 + DESCRIPTOR_CLEAR_MS).notes == (PlayerNote.OUT_OF_OPEN_FILES,)


def noted() -> PlayerJudge:
    subject = running()
    subject.descriptors(ONE, 1024, 1024, 0)
    subject.heard(RendererNamed(ONE, "llvmpipe"), 0)
    subject.heard(CannotDraw(ONE, True), 0)
    return subject


def test_notes_go_with_their_run():
    ended = noted()
    gone(ended, ONE, 1000)
    assert ended.state(1000 + ENDED_WINDOW_MS).notes == ()
    replaced = noted()
    up(replaced, TWO, 1000)
    assert replaced.state(1000).notes == ()
    assert restarting(noted(), 1000)[2].notes == ()             # between the stop and the start


@pytest.mark.parametrize(("open_files", "soft", "low", "out"), [
    (819, 1024, False, False), (820, 1024, True, False),
    (1024 - DESCRIPTOR_LIMIT_HEADROOM - 1, 1024, True, False), (1024 - DESCRIPTOR_LIMIT_HEADROOM, 1024, True, True),
    (800, 1000, True, False), (799, 1000, False, False),
])
def test_the_open_file_thresholds(open_files, soft, low, out):
    assert (descriptor_pressure(open_files, soft), descriptor_at_limit(open_files, soft)) == (low, out)


@pytest.mark.parametrize(("open_files", "soft"), [("12", 1024), (True, 1024), (-1, 1024), (1, 0), (1, 1.5)])
def test_a_malformed_sample_is_refused(open_files, soft):
    for rule in (descriptor_pressure, descriptor_at_limit):
        with pytest.raises(ValueError, match="^descriptor_fact$"):
            rule(open_files, soft)


@pytest.mark.parametrize(("renderer", "software"), [
    ("llvmpipe (LLVM 15.0.6, 256 bits)", True), ("softpipe", True), ("Software Rasterizer", True),
    ("zink Vulkan 1.3(llvmpipe (LLVM 15.0.6))", True), ("swrast", True),
    ("V3D 7.1.10.2", False), ("Mesa Intel(R) UHD Graphics 630", False), ("", False),
])
def test_software_renderers_are_named(renderer, software):
    assert software_renderer(renderer) is software
