"""The broker's main loop gives the Player's judge what each turn finds and states the Player to the
bus and the node feed alike (decision 0038; `broker_runner.PlayerStatement`), samples its open files
(1b P1b), and tells Display the current run (decision 0034, S4b part 4). The judge's own rules are
test_player_state.py's. The broker speaks to no Central (S4c)."""
import queue
from types import SimpleNamespace
from uuid import uuid4

from node.apps.test_app_descriptors import proc_tree
from node.test_node_linux_adapters import store as boot_store
from node.test_node_probe_broker import BOOT, statement
from test_node_boot import environment

from appliance.apps import broker_runner
from appliance.apps.broker import Launch, RunningApp
from appliance.apps.broker_runner import BrokerLoop, answer_broker_feed
from appliance.apps.descriptors import DESCRIPTOR_SAMPLE_MS
from appliance.apps.player_state import ENDED_WINDOW_MS, Answered
from appliance.apps.probe import AppRunKey
from appliance.apps.restart import RestartAsks
from appliance.feed import Feed
from appliance.kernel.app_facts import PLAYER_STATED
from contracts.layers import PlayerNote
from contracts.node_protocol import NodeProcessIdentity

TICKS = 31751781


def running_app(pid: int, epoch: int) -> RunningApp:
    return RunningApp(environment("a"), NodeProcessIdentity(pid, TICKS + pid, uuid4()), epoch, uuid4())


def broker_loop(tmp_path, monkeypatch):
    """One BrokerLoop over fakes, a real judge and a fake /proc: `state["running"]` is each turn's app
    run, `state["launch"]` the driver's launch record and `state["ms"]` the loop's clock."""
    monkeypatch.setattr(broker_runner, "boottime_ms", lambda: 1000)
    store = boot_store(tmp_path / "broker", uuid4())
    state = {"running": None, "launch": None, "ms": 0}
    feed = Feed(512)
    told: list[AppRunKey | None] = []
    probes = SimpleNamespace(check=lambda: None, publish_run=lambda run: None, feed=feed)
    loop = BrokerLoop(broker=SimpleNamespace(reconcile=lambda **_: None), store=store,
                      driver=SimpleNamespace(current=lambda: state["running"], launched=lambda: state["launch"]),
                      listener=SimpleNamespace(serve_one=lambda: None),
                      probes=probes, feeds=SimpleNamespace(serve=lambda: None),
                      display=SimpleNamespace(tell=lambda run: told.append(run) or True),
                      player=statement(feed, clock=lambda: state["ms"]), heard=queue.SimpleQueue(),
                      asks=RestartAsks(None, boot=str(BOOT)), clock=lambda: state["ms"], proc=tmp_path / "proc")
    loop.told = told
    return loop, feed, state, store


def stated(feed):
    """Every statement on the feed, as (word, notes, run)."""
    return [(event.value["state"], event.value["notes"], event.value["run"])
            for event in feed.read(0, incarnation=None, limit=64).events if event.kind == PLAYER_STATED]


def test_each_change_is_stated_once_and_every_page_holds_the_statement(tmp_path, monkeypatch):
    """A run that stays up, frozen or down is said once however long it holds (issue #125, CI's PID1
    `dark` leg, 2026-11-19: nothing repeats on a timer), and every feed page carries it. Mutation
    probe: append the statement on every turn -> repeats."""
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running = running_app(396, 1)
        run = AppRunKey.of(running).document()
        assert stated(feed) == [("starting_up", [], None)]          # before any turn
        state["running"], state["launch"] = running, Launch(1, None, 0, running)   # the record outlives the run
        loop.turn()
        loop.heard.put(Answered(AppRunKey.of(running)))
        for ms in range(0, 120_000, 1000):  # two minutes of turns, one a second
            state["ms"] = ms
            loop.turn()
        up = [("starting_up", [], None), ("starting_up", [], run), ("running", [], run)]
        assert stated(feed) == up
        state["running"] = None
        for ms in range(120_000, 240_000, 1000):
            state["ms"] = ms
            loop.turn()
        assert stated(feed) == [*up, ("stopped", [], run)]          # the run that ended, for the card
        page = answer_broker_feed(feed, loop.player, {"after": 0})
        assert page[PLAYER_STATED] == {"state": "stopped", "notes": [], "run": run}
    finally:
        store.close()


def test_an_answer_heard_before_the_turn_that_finds_the_run_counts(tmp_path, monkeypatch):
    """The probe thread may hear a new run before the loop's next turn: the fact waits in the queue
    and is judged after the turn that names the run. Mutation probe: hear before judging the turn ->
    the answer is dropped as another run's."""
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        state["running"] = running_app(396, 1)
        loop.heard.put(Answered(AppRunKey.of(state["running"])))
        loop.turn()
        assert [word for word, _, _ in stated(feed)] == ["starting_up", "running"]
    finally:
        store.close()


def test_a_turn_that_cannot_observe_still_hears_and_states(tmp_path, monkeypatch):
    """An unknown turn (a driver fault) judges no run gone, and what time decides is still stated."""
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running = running_app(396, 1)
        state["running"], state["launch"] = running, Launch(1, None, 0, running)
        loop.turn()

        def unreadable():
            raise ValueError("app_process_ambiguous")
        loop.driver.current = unreadable
        state["ms"] = 10 * ENDED_WINDOW_MS
        loop.heard.put(Answered(AppRunKey.of(running)))
        loop.turn()
        assert stated(feed)[-1][0] == "running"
    finally:
        store.close()


def test_every_known_turn_hands_display_the_current_run(tmp_path, monkeypatch):
    """`DisplayRuns.tell` gets each known turn's run (it alone decides whether to send)."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        first = running_app(396, 1)
        for running in (None, first, first, None):
            state["running"] = running
            loop.turn()
        assert loop.told == [None, AppRunKey.of(first), AppRunKey.of(first), None]
    finally:
        store.close()


def test_open_files_are_sampled_once_per_sample_period(tmp_path, monkeypatch):
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    samples = []
    try:
        running = running_app(396, 1)
        proc_tree(loop.proc, 396, TICKS + 396, open_files=1000)
        judged = loop.player.judge.descriptors
        loop.player.judge.descriptors = lambda *sample: (samples.append(sample), judged(*sample))
        state["running"] = running
        for ms in range(0, 2 * DESCRIPTOR_SAMPLE_MS + 1, 1000):  # a turn each second
            state["ms"] = ms
            loop.turn()
        assert samples == [(AppRunKey.of(running), 1000, 1024, ms)
                           for ms in (0, DESCRIPTOR_SAMPLE_MS, 2 * DESCRIPTOR_SAMPLE_MS)]
        assert stated(feed)[-1][1] == [PlayerNote.LOW_ON_OPEN_FILES.value]
        state["running"] = running_app(397, 2)  # a new run is sampled at once
        proc_tree(loop.proc, 397, TICKS + 397, open_files=12)
        state["ms"] += 1000
        loop.turn()
        assert samples[-1][:2] == (AppRunKey.of(state["running"]), 12) and stated(feed)[-1][1] == []
    finally:
        store.close()


def test_a_pid_now_naming_another_process_is_not_sampled(tmp_path, monkeypatch):
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        proc_tree(loop.proc, 396, TICKS + 1, open_files=1024)  # pid 396 was reused
        state["running"] = running_app(396, 1)
        loop.turn()
        state["ms"] = DESCRIPTOR_SAMPLE_MS
        loop.turn()
        assert stated(feed)[-1] == ("starting_up", [], AppRunKey.of(state["running"]).document())
    finally:
        store.close()
