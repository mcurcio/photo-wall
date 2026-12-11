"""Restart app (decision 0036, owner decision O1): a person's request is the fourth cause of a start.
One request stops the current run and starts exactly one; the broker never repeats it; a run that
dies again stays `down` (issue #125 stands for everything a person did not ask).

The real `AppEffectBroker` runs over the demo's recording driver (with the stop a restart asks),
and the real `BrokerLoop` turn carries an ask from the bus method's slot (`RestartAsks`, which judges
the whole ask: contracts/node_player.py) to the broker and states the Player at each step. The bus
line's session is built and never started: the method's handler and the state key need no bus. The
method called across a real bus and leaf is tests/integration/test_node_bus_apps.py's.

Mutation probes (each run, each failing a test here):
- drop `restart`'s guard (a restart in flight, or the newest request's own name) -> a second
  request stops the run again and the same request restarts a `down` run:
  test_a_second_request_while_one_is_in_flight_is_one_restart and
  test_a_run_that_dies_after_the_restart_stays_down fail;
- leave the record in phase `stopping` after the one start (`_restart_turn`) -> a run that dies on
  its own is started again: test_a_run_that_dies_after_the_restart_stays_down fails;
- judge the run before the request id (`RestartAsks.ask`) -> an ask served on a Node whose broker
  has prepared nothing yet is refused: test_the_order_of_judging fails.
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import replace
from typing import get_args
from uuid import UUID, uuid4

import pytest
from node.test_node_linux_adapters import store as boot_store
from node.test_node_probe_broker import BOOT, loop_for
from support.node_doubles import MemoryEffectJournal, RecordingAppDriver

from appliance.apps import process_linux as linux
from appliance.apps.broker import (
    AppEffectBroker,
    ColdStart,
    EffectRecord,
    PurposefulRestart,
    Restart,
    RestartStep,
    StartCause,
)
from appliance.apps.bus import APPS_SLICE, APPS_STATE, BusPlayerLine, apps_session
from appliance.apps.bus import _restart_method as restart_method
from appliance.apps.lifecycle_storage import FileEffectJournal
from appliance.apps.player_state import ENDED_WINDOW_MS, Answered
from appliance.apps.probe import AppRunKey
from appliance.apps.restart import CurrentPlayer, RestartAsks
from contracts.app_environment import AppEnvironmentRefV2
from contracts.layers import PlayerRestartOutcome, PlayerWord
from contracts.node_link import STORE_LINES
from contracts.node_player import (
    APPS_COMPONENT,
    PLAYER_STATE_BYTES,
    PLAYER_STATE_KEY,
    PlayerRestart,
    PlayerState,
    decode_player_restart_answer,
    decode_player_state,
    encode_player_restart,
)
from nodeapi.buffers import Role, role_of
from nodeapi.envelope import MethodCall

FIRST, SECOND = "0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e0001", "0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e0002"
THIRD = "0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e0003"
OTHER_BOOT = "00000000-0000-4000-8000-000000000001"
RUN_1, RUN_2 = f"{BOOT}.1", f"{BOOT}.2"
ACCEPTED, DONE = PlayerRestartOutcome.ACCEPTED, PlayerRestartOutcome.ALREADY_DONE
BUSY, UNPREPARED = PlayerRestartOutcome.ANOTHER_IN_PROGRESS, PlayerRestartOutcome.PLAYER_NOT_PREPARED


def env() -> AppEnvironmentRefV2:
    return AppEnvironmentRefV2("a" * 64, 100, "b" * 64, "player", "1.0", "arm64",
                               "c" * 64, "d" * 64, "/usr/bin/player", "base", "gfx", "plugin")


class StoppableDriver(RecordingAppDriver):
    """The recording driver with the stop a person's restart asks: recorded, never waited for. The
    test ends the run itself (`running = None`), as PID1 does some turns later."""

    refuse_stop = False

    def stop(self):
        self.calls.append("stop")
        if self.refuse_stop:
            raise OSError("systemctl refused")


def cold(journal=None):
    driver = StoppableDriver()
    broker = AppEffectBroker(boot_id=UUID(int=1), offer_id=UUID(int=2), authorized_environment=env(),
                             journal=journal or MemoryEffectJournal(), driver=driver)
    assert broker.cold_start(ColdStart(UUID(int=3), UUID(int=1), UUID(int=2), env())).phase == "running"
    return broker, driver


def starts(driver) -> int:
    return driver.calls.count("start_simulated_process")


def stops(driver) -> int:
    return driver.calls.count("stop")


def turns(broker, count: int = 10):
    return [broker.reconcile() for _ in range(count)][-1]


# -- the broker --------------------------------------------------------------------------------


def test_a_person_is_the_fourth_cause_of_a_start():
    assert get_args(StartCause) == ("cold_start", "display_restarted_on_purpose", "asked_by_a_person")


def test_a_persons_request_stops_the_run_and_starts_exactly_one():
    """The run is asked to stop once and nothing starts while it lives or its unit is still
    loaded; once it is gone exactly one run starts, a new epoch, and no later turn starts another."""
    broker, driver = cold()
    first = driver.running
    record = broker.restart(FIRST)
    assert (record.phase, record.restart) == ("stopping", Restart(FIRST, "stopping"))
    assert (stops(driver), starts(driver)) == (1, 1)
    assert turns(broker, 5).phase == "stopping" and starts(driver) == 1     # the old run still lives
    driver.running, driver.collected = None, False                           # stopped, unit not yet unloaded
    assert turns(broker, 5).phase == "stopping" and starts(driver) == 1
    driver.collected = True
    record = broker.reconcile()
    assert (record.phase, record.restart, record.fault) == ("running", Restart(FIRST, "app_started"), None)
    assert record.running.app_epoch == first.app_epoch + 1 and record.running != first
    assert turns(broker).phase == "running"
    assert (stops(driver), starts(driver)) == (1, 2)


def test_a_run_that_dies_after_the_restart_stays_down():
    """Issue #125 stands: the restarted run's own exit is `down`, nothing starts it, and the
    request that restarted it is never served again, whoever sends it."""
    broker, driver = cold()
    broker.restart(FIRST)
    driver.running = None
    assert broker.reconcile().phase == "running" and starts(driver) == 2
    driver.running = None                                    # the new run dies on its own
    record = turns(broker)
    assert (record.phase, record.fault, record.restart) == ("down", "process_exited", Restart(FIRST, "app_started"))
    assert broker.restart(FIRST) == record                  # the same request again: nothing
    assert turns(broker).phase == "down"
    assert (stops(driver), starts(driver)) == (1, 2)


def test_a_second_request_while_one_is_in_flight_is_one_restart():
    broker, driver = cold()
    broker.restart(FIRST)
    record = broker.restart(SECOND)                         # the run is still stopping
    assert record.restart == Restart(FIRST, "stopping") and stops(driver) == 1
    driver.running = None
    assert turns(broker).restart == Restart(FIRST, "app_started")
    assert (stops(driver), starts(driver)) == (1, 2)


def test_a_new_request_after_the_restart_is_a_new_restart():
    """Never repeated by the broker; a person may ask again."""
    broker, driver = cold()
    broker.restart(FIRST)
    driver.running = None
    turns(broker)
    assert broker.restart(SECOND).restart == Restart(SECOND, "stopping")
    driver.running = None
    assert turns(broker).restart == Restart(SECOND, "app_started")
    assert (stops(driver), starts(driver)) == (2, 3)


def test_a_down_run_is_started_once_with_nothing_to_stop():
    """The case Restart app is for: the run died and stays `down`; the request starts one run."""
    broker, driver = cold()
    driver.running = None
    assert turns(broker).phase == "down"
    assert broker.restart(FIRST).phase == "stopping" and stops(driver) == 0
    record = turns(broker)
    assert (record.phase, record.restart, record.exited_under) == ("running", Restart(FIRST, "app_started"), None)
    assert starts(driver) == 2


def test_a_start_that_raises_ends_the_restart_and_is_never_asked_again():
    broker, driver = cold()
    broker.restart(FIRST)
    driver.running = None
    attempts = []

    def failing(environment, operation_id):
        attempts.append(operation_id)
        raise OSError("spawn failed")
    driver.start = failing
    record = broker.reconcile()
    assert (record.phase, record.fault, record.restart) == (
        "effect_unknown", "start_outcome_unknown", Restart(FIRST, "not_started"))
    del driver.start
    assert turns(broker).phase == "effect_unknown" and broker.restart(FIRST).phase == "effect_unknown"
    assert attempts == [UUID(int=3)] and starts(driver) == 1


def test_a_refused_stop_ends_the_restart_and_leaves_the_run_as_it_was():
    broker, driver = cold()
    driver.refuse_stop = True
    record = broker.restart(FIRST)
    assert (record.phase, record.restart) == ("running", Restart(FIRST, "not_stopped"))
    assert turns(broker).phase == "running"
    assert (stops(driver), starts(driver)) == (1, 1)


def test_a_broker_that_died_between_the_stop_and_the_start_ends_the_restart_without_a_second_start():
    """The journal says `app_stopped` with the start's intent and no outcome: the next broker never
    starts for it. A run found is the restart's; none is `not_started`."""
    for found, step, phase in ((True, "app_started", "running"), (False, "not_started", "effect_unknown")):
        broker, driver = cold()
        command = broker.journal.current().command
        running = driver.running
        broker.journal.put(EffectRecord(command, "intent_start", restart=Restart(FIRST, "app_stopped")))
        driver.running = running if found else None
        record = turns(broker)
        assert (record.phase, record.restart) == (phase, Restart(FIRST, step))
        assert starts(driver) == 1


def test_a_restart_is_a_request_name_and_a_step():
    for step in get_args(RestartStep):
        assert Restart(FIRST, step).in_flight is (step in ("stopping", "app_stopped"))
    for bad in (("", "stopping"), ("a b", "stopping"), ("x" * 65, "stopping"), (FIRST, "showing"), (7, "stopping")):
        with pytest.raises(ValueError, match="^restart_invalid$"):
            Restart(*bad)


def test_the_journal_keeps_a_restart_and_refuses_one_it_cannot_read(tmp_path):
    store = boot_store(tmp_path, uuid4())
    journal = FileEffectJournal(store)
    command = ColdStart(UUID(int=3), UUID(int=1), UUID(int=2), env())
    stopping = EffectRecord(command, "stopping", restart=Restart(FIRST, "stopping"))
    journal.put(stopping)
    assert FileEffectJournal(store).current() == stopping
    journal.put(EffectRecord(command, "down", None, "process_exited", "weston", Restart(FIRST, "app_started")))
    assert FileEffectJournal(store).current().restart == Restart(FIRST, "app_started")
    row = journal.data["records"][str(command.operation_id)]
    for bad in ({"request_id": FIRST}, {"request_id": FIRST, "step": "showing"}, "r1",
                {"request_id": FIRST, "step": "stopping"}):      # `stopping` on a record that is `down`
        store.write("effects", {"current": journal.data["current"],
                                "records": {str(command.operation_id): {**row, "restart": bad}}})
        with pytest.raises(ValueError, match="^effect_journal_identity_or_phase$"):
            FileEffectJournal(store)
    del row["restart"]                                       # a record written before a person could ask
    store.write("effects", {"current": journal.data["current"], "records": {str(command.operation_id): row}})
    assert FileEffectJournal(store).current().restart is None
    store.close()


def test_the_stop_asks_pid1_once_and_a_unit_already_gone_is_no_fault(tmp_path, monkeypatch):
    driver = linux.SystemdAppProcessDriver(tmp_path / "roots", None, base_abi="b", graphics_abi="g",
                                           plugin_abi="p")
    asked = []

    def run(command, **kwargs):
        asked.append(command)
        if kwargs.get("check") and refused:
            raise linux.subprocess.CalledProcessError(5, command)
    monkeypatch.setattr(linux.subprocess, "run", run)
    refused = False
    driver.stop()
    assert asked == [["/usr/bin/systemctl", "--no-block", "stop", linux.UNIT]]
    refused = True
    monkeypatch.setattr(linux, "systemctl_show", lambda unit: {"LoadState": "not-found"})
    driver.stop()                                            # gone between the look and the ask
    monkeypatch.setattr(linux, "systemctl_show", lambda unit: {"LoadState": "loaded"})
    with pytest.raises(linux.subprocess.CalledProcessError):
        driver.stop()


def test_the_stop_done_is_told_before_the_start_and_only_for_a_persons_restart():
    """The start takes seconds (systemd-run, then finding the process), so the broker's caller is told
    the journalled `app_stopped` record first; Display's own relaunch tells nothing."""
    broker, driver = cold()
    told = []
    broker.restart(FIRST)
    broker.reconcile(stopped=lambda record: told.append((record, starts(driver))))
    assert told == []                                        # the old run still lives
    driver.running = None
    broker.reconcile(stopped=lambda record: told.append((record, starts(driver))))
    (record, started), = told
    assert (record.phase, record.restart, started) == ("intent_start", Restart(FIRST, "app_stopped"), 1)
    assert starts(driver) == 2


# -- the slot -----------------------------------------------------------------------------------


def asking(request_id: str, run: str | None = RUN_1, boot: str = str(BOOT)) -> PlayerRestart:
    return PlayerRestart(request_id=request_id, boot=boot, run=run)


def slot(newest: Restart | None = None, run: str | None = RUN_1, *, prepared: bool = True) -> RestartAsks:
    asks = RestartAsks(newest, boot=str(BOOT))
    asks.current(CurrentPlayer(str(BOOT), prepared, run))
    return asks


def test_the_order_of_judging():
    """The request, then the boot, then whether there is anything to start, then the run, then a
    restart in progress: each ask here is refused by one check and by every later one too."""
    unprepared = RestartAsks(Restart(FIRST, "app_started"), boot=str(BOOT))   # before the first turn
    assert unprepared.ask(asking(FIRST, None)) is DONE
    assert unprepared.ask(asking(SECOND, None, OTHER_BOOT)) is DONE
    assert unprepared.ask(asking(SECOND, RUN_2)) is UNPREPARED
    asks = slot()
    assert asks.ask(asking(FIRST)) is ACCEPTED
    assert asks.ask(asking(FIRST)) is DONE                  # delivered twice
    assert asks.ask(asking(SECOND, RUN_2)) is DONE           # its run is not the current one
    assert asks.ask(asking(SECOND, None)) is DONE            # "none running", and one is
    assert asks.ask(asking(SECOND)) is BUSY
    assert asks.take() == asking(FIRST) and asks.take() is None   # one, handed to the loop once


def test_a_refused_ask_is_not_served_and_may_be_asked_again():
    asks = slot()
    assert (asks.ask(asking(FIRST)), asks.ask(asking(SECOND))) == (ACCEPTED, BUSY)
    asks.take()
    asks.settle(FIRST)
    asks.current(CurrentPlayer(str(BOOT), True, RUN_2))
    assert asks.ask(asking(SECOND, RUN_2)) is ACCEPTED and asks.take() == asking(SECOND, RUN_2)
    asks.settle(SECOND)
    for served in (FIRST, SECOND):                           # every id served this boot, not the newest alone
        assert asks.ask(asking(served, RUN_2)) is DONE


def test_an_ask_for_no_run_starts_a_stopped_player_and_nothing_on_a_running_one():
    assert slot(run=None).ask(asking(FIRST, None)) is ACCEPTED
    assert slot().ask(asking(FIRST, None)) is DONE
    assert slot(run=None).ask(asking(FIRST)) is DONE         # the run it names has ended


def test_an_accepted_ask_whose_run_ended_meanwhile_is_over():
    asks = slot()
    assert asks.ask(asking(FIRST)) is ACCEPTED
    asks.current(CurrentPlayer(str(BOOT), True, RUN_2))
    assert asks.take() is None
    assert asks.ask(asking(SECOND, RUN_2)) is ACCEPTED       # nothing is left in progress


def test_a_settle_never_ends_an_ask_the_loop_has_not_taken():
    asks = slot(Restart(FIRST, "app_started"))
    assert asks.ask(asking(SECOND)) is ACCEPTED
    asks.settle(FIRST)                                       # the loop's turn still sees the old restart
    asks.settle(SECOND)
    assert asks.ask(asking(THIRD)) is BUSY and asks.take() == asking(SECOND)


def test_a_broker_started_again_mid_restart_holds_it_in_progress():
    asks = slot(Restart(FIRST, "stopping"))
    assert (asks.ask(asking(FIRST)), asks.ask(asking(SECOND))) == (DONE, BUSY) and asks.take() is None


# -- the loop -----------------------------------------------------------------------------------


@pytest.fixture
def restart_loop(tmp_path, monkeypatch):
    """(loop, driver): the real turn over the real broker, judge and slot and the recording driver, an
    ask arriving as the bus method leaves it. `loop.said` is what the bus line was told."""
    loop, _feed, _driver, _running, store = loop_for(tmp_path, monkeypatch)
    loop.broker, loop.driver = cold()
    loop.record = loop.broker.journal.current()
    loop.turn()
    loop.heard.put(Answered(AppRunKey.of(loop.driver.running)))
    loop.turn()
    assert loop.said[-1].state is PlayerWord.RUNNING
    del loop.said[:-1]
    yield loop, loop.driver
    loop.probes.close()
    store.close()


def words(loop) -> list[tuple[str, str | None, str | None, str | None]]:
    """Each statement since the fixture: (word, run, the restart's step, its new run)."""
    return [(stated.state.value, stated.run, *((None, None) if stated.last_restart is None else (
        stated.last_restart.step.value, stated.last_restart.new_run))) for stated in loop.said]


def test_the_loop_carries_one_ask_to_one_restart_and_states_each_step(restart_loop):
    """Three asks from the session's thread, one of them the first delivered twice: the loop's thread
    stops the run once and starts once. Starting up with `stopped` is said while the new run is still
    being started. A later ask naming the old run starts nothing, and when the new run dies nothing
    starts it."""
    loop, driver = restart_loop
    asks, answers = loop.asks, []
    session = threading.Thread(target=lambda: answers.extend(
        asks.ask(asking(request)) for request in (FIRST, FIRST, SECOND)), name="nodeapi-apps")
    session.start()
    session.join()
    assert answers == [ACCEPTED, DONE, BUSY] and stops(driver) == 0   # nothing on its thread
    for _ in range(3):
        loop.turn()
        loop.now += ENDED_WINDOW_MS                          # a slow stop is never Stopped
    assert (stops(driver), starts(driver), len(loop.said)) == (1, 1, 1)
    start, between = driver.start, []
    driver.start = lambda *args: (between.append(words(loop)[-1]), start(*args))[1]
    driver.running = None                                    # PID1 stopped it
    loop.turn()
    assert between == [("starting_up", None, "stopped", None)]
    loop.heard.put(Answered(AppRunKey.of(driver.running)))
    loop.turn()
    assert (stops(driver), starts(driver)) == (1, 2)
    restarted = [("running", RUN_1, None, None), ("starting_up", None, "stopped", None),
                 ("starting_up", RUN_2, "started", RUN_2), ("running", RUN_2, "started", RUN_2)]
    assert words(loop) == restarted
    assert asks.ask(asking(SECOND)) is DONE                  # it names the run the first one replaced
    driver.running = None                                    # and the new one dies, on its own
    for _ in range(3):
        loop.turn()
        loop.now += ENDED_WINDOW_MS
    assert loop.broker.journal.current().phase == "down"
    assert words(loop) == [*restarted, ("stopped", None, "started", RUN_2)]
    assert (stops(driver), starts(driver)) == (1, 2)
    assert asks.ask(asking(THIRD, None)) is ACCEPTED         # a person starts it again
    loop.turn()
    assert (stops(driver), starts(driver)) == (1, 3)


def test_displays_own_restart_is_stated_starting_up_until_the_new_run_answers(restart_loop):
    """The signal range restart on the test Node, 2026-12-10: the Player was gone 5.5 s and read Stopped.
    Mutation probe: never ask `display_restarting` in the loop -> "stopped" is stated."""
    loop, driver = restart_loop
    driver.launch = replace(driver.launch, display="a1" * 16)
    driver.running, driver.display, driver.purposeful = None, None, PurposefulRestart("a1" * 16)
    for _ in range(3):
        loop.turn()
        loop.now += ENDED_WINDOW_MS
    driver.display = "b2" * 16                               # the new Weston is up
    loop.turn()
    loop.heard.put(Answered(AppRunKey.of(driver.running)))
    loop.turn()
    assert words(loop) == [("running", RUN_1, None, None), ("starting_up", None, None, None),
                           ("starting_up", RUN_2, None, None), ("running", RUN_2, None, None)]
    assert (stops(driver), starts(driver)) == (0, 2)


def test_an_ask_the_broker_cannot_begin_is_over(restart_loop):
    """A journal fault: the ask ends, so the slot is not held in progress for the rest of the boot."""
    loop, driver = restart_loop

    def refuse(request_id):
        raise OSError("journal")
    loop.broker.restart = refuse
    assert loop.asks.ask(asking(FIRST)) is ACCEPTED
    loop.turn()
    assert loop.asks.ask(asking(SECOND)) is ACCEPTED and len(loop.said) == 1 and stops(driver) == 0


# -- the bus line -------------------------------------------------------------------------------


def test_the_apps_line_holds_the_player_key_and_records_take_the_rest():
    line = STORE_LINES[APPS_COMPONENT]
    assert APPS_STATE.sizes[PLAYER_STATE_KEY] == PLAYER_STATE_BYTES
    roles = sorted(role_of(config).value for config in APPS_SLICE.buffers)
    assert roles == sorted([Role.EVENTS.value, Role.STATE.value])
    assert sum(config.max_bytes for config in APPS_SLICE.buffers) == line.max_bytes
    assert len(APPS_SLICE.buffers) <= line.streams
    assert APPS_SLICE.captures("apps.record.player") == "RECORD_apps"
    assert APPS_SLICE.captures("apps.record.call") == "RECORD_apps"     # a session with a method needs it


def test_the_method_answers_from_the_slot_and_stops_nothing():
    asks = slot()
    method = restart_method(asks)

    def call(ask: PlayerRestart) -> PlayerRestartOutcome:
        raw = asyncio.run(method(MethodCall("restart", encode_player_restart(ask), "central")))
        return decode_player_restart_answer(raw).outcome
    assert (call(asking(FIRST)), call(asking(SECOND)), call(asking(FIRST))) == (ACCEPTED, BUSY, DONE)
    assert asks.take() == asking(FIRST)
    for bad in (b"", b"{}", b'{"request_id":"r"}', encode_player_restart(asking(THIRD))[:-1] + b',"reason":"x"}'):
        with pytest.raises(ValueError, match="^player_restart$"):
            asyncio.run(method(MethodCall("restart", bad, "central")))
    assert asks.take() is None                               # an ask that does not decode restarts nothing


def test_the_line_holds_the_newest_statement_on_the_session_without_a_bus():
    session = apps_session("digest", slot())                 # never started: no bus at all
    line, emitted = BusPlayerLine(session), []
    session.events.emit = lambda subject, payload, *, schema_major: emitted.append((subject, payload, schema_major))
    first = PlayerState(state=PlayerWord.STARTING_UP, boot=str(BOOT), run=None, version="1.0", notes=(),
                        last_restart=None)
    second = PlayerState(state=PlayerWord.RUNNING, boot=str(BOOT), run=RUN_1, version="1.0", notes=(),
                         last_restart=None)
    began = time.monotonic()
    for stated in (first, first, second, second):
        line.state(stated)
    assert time.monotonic() - began < 0.5                    # it only queues
    assert decode_player_state(session.state.get(PLAYER_STATE_KEY)) == second
    assert [(subject, decode_player_state(payload), major) for subject, payload, major in emitted] == [
        ("record.player", first, 2), ("record.player", second, 2)]
