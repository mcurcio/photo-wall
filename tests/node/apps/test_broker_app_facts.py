"""The broker's main loop gives the Player's judge what each turn finds and states the Player to the
bus and the node feed alike (decision 0038; `broker_runner.PlayerStatement`), keeps of the run what a
broker that starts again needs (issue #137; `broker_runner.RunRecord`), samples its open files (1b
P1b), and tells Display the current run (decision 0034, S4b part 4). The judge's own rules are
test_player_state.py's. The broker speaks to no Central (S4c)."""
import queue
from types import SimpleNamespace
from uuid import uuid4

import pytest
from node.apps.test_app_descriptors import proc_tree
from node.test_node_linux_adapters import store as boot_store
from node.test_node_probe_broker import BOOT, NO_NEWS, statement
from support.repo import REPO
from test_node_boot import environment

from appliance.apps import broker_runner
from appliance.apps.broker import Launch, RunningApp
from appliance.apps.broker_runner import RUN_RECORD, BrokerLoop, RunRecord, answer_broker_feed
from appliance.apps.descriptors import DESCRIPTOR_SAMPLE_MS
from appliance.apps.player_state import ENDED_WINDOW_MS, Answered, KeptRun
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
    pages: list[dict] = []          # what a reader that reads every turn's page is told, repeats dropped

    def serve():
        page = answer_broker_feed(feed, loop.player, {"after": 0})[PLAYER_STATED]
        pages.extend([page] if page not in pages[-1:] else [])
    probes = SimpleNamespace(check=lambda: None, publish_run=lambda run: None, feed=feed)
    loop = BrokerLoop(broker=SimpleNamespace(reconcile=lambda **_: None), store=store,
                      driver=SimpleNamespace(current=lambda: state["running"], launched=lambda: state["launch"]),
                      listener=SimpleNamespace(serve_one=lambda: None),
                      probes=probes, feeds=SimpleNamespace(serve=serve),
                      display=SimpleNamespace(tell=lambda run: told.append(run) or True),
                      player=statement(store, clock=lambda: state["ms"]), heard=queue.SimpleQueue(),
                      asks=RestartAsks(None, boot=str(BOOT)), command=None, start=NO_NEWS, look_again=lambda: None,
                      clock=lambda: state["ms"], proc=tmp_path / "proc")
    loop.told, loop.pages = told, pages
    return loop, feed, state, store


def stated(loop):
    """Every statement the pages held, as (word, notes, run)."""
    return [(page["state"], page["notes"], page["run"]) for page in loop.pages]


def started_again(loop, state):
    """The statement of a broker process that starts again within the boot, over the same boot store
    and driver, before its first turn."""
    return statement(loop.store, driver=loop.driver, record=SimpleNamespace(restart=None, phase="running"),
                     clock=lambda: state["ms"])


def test_every_page_holds_the_statement_and_a_run_that_stays_so_changes_nothing(tmp_path, monkeypatch):
    """A run that stays up, frozen or down changes nothing however long it holds (issue #125, CI's
    PID1 `dark` leg, 2026-11-19: nothing repeats on a timer), every feed page carries the statement
    and no event does. Mutation probe: date the end from every turn -> its time moves."""
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running = running_app(396, 1)
        run = AppRunKey.of(running).document()
        assert loop.player.document == {"state": "starting_up", "why": None, "notes": [], "run": None, "since_ms": None,
                                        "frames": []}
        state["running"], state["launch"] = running, Launch(1, None, 0, running)   # the record outlives the run
        loop.turn()
        loop.heard.put(Answered(AppRunKey.of(running)))
        for ms in range(0, 120_000, 1000):  # two minutes of turns, one a second
            state["ms"] = ms
            loop.turn()
        up = [("starting_up", [], run), ("running", [], run)]
        assert stated(loop) == up
        state["running"] = None
        for ms in range(120_000, 240_000, 1000):
            state["ms"] = ms
            loop.turn()
        assert stated(loop) == [*up, ("stopped", [], run)]          # the run that ended, for the card
        assert loop.pages[-1] == {"state": "stopped", "why": "ended", "notes": [], "run": run, "since_ms": 120_000,
                                  "frames": []}
        assert feed.read(0, incarnation=None).events == ()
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
        assert [word for word, _, _ in stated(loop)] == ["running"]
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
        assert stated(loop)[-1][0] == "running"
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
        assert stated(loop)[-1][1] == [PlayerNote.LOW_ON_OPEN_FILES.value]
        state["running"] = running_app(397, 2)  # a new run is sampled at once
        proc_tree(loop.proc, 397, TICKS + 397, open_files=12)
        state["ms"] += 1000
        loop.turn()
        assert samples[-1][:2] == (AppRunKey.of(state["running"]), 12) and stated(loop)[-1][1] == []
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
        assert stated(loop)[-1] == ("starting_up", [], AppRunKey.of(state["running"]).document())
    finally:
        store.close()


# -- a broker that starts again (issue #137) ---------------------------------------------------


def test_an_unreadable_launch_record_keeps_the_run_and_when_it_ended(tmp_path, monkeypatch):
    """A turn whose launch record cannot be read is no news: the run stays named and the time it was
    first found gone stays, through the glitch, after it, and for a broker that starts again on the
    unreadable record. Mutation probe: let `player_statement` raise -> the broker dies at each start."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running, record = running_app(396, 1), {"readable": True}

        def launched():
            if not record["readable"]:
                raise OSError("launch record unreadable")
            return Launch(1, None, 0, running)

        loop.driver.launched = launched
        for ms, current, readable in ((0, running, True), (1000, None, True), (2000, None, False),
                                      (3000, None, True), (1000 + ENDED_WINDOW_MS, None, False)):
            state["running"], state["ms"], record["readable"] = current, ms, readable
            loop.turn()
        dead = {"state": "stopped", "why": "ended", "notes": [], "run": AppRunKey.of(running).document(), "since_ms": 1000,
                "frames": []}
        assert loop.pages[-1] == dead
        state["ms"] = 600_000
        assert started_again(loop, state).document == dead
    finally:
        store.close()


def test_the_kept_run_is_written_only_when_it_changes(tmp_path, monkeypatch):
    """Mutation probe: write the record on every turn -> one write per turn."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        written, write = [], store.write
        monkeypatch.setattr(store, "write", lambda name, value: written.append(name) or write(name, value))
        running = running_app(396, 1)
        state["launch"] = Launch(1, None, 0, running)
        for ms, current in enumerate((running,) * 5 + (None,) * 15):
            state["running"], state["ms"] = current, ms * 1000
            loop.turn()
        assert loop.pages[-1]["state"] == "stopped"
        assert written == [RUN_RECORD] * 2                          # started, then gone
        assert RunRecord(store).kept == KeptRun(AppRunKey.of(running), gone_ms=5000)
    finally:
        store.close()


KEPT = KeptRun(AppRunKey(uuid4(), 396, TICKS, 1)).document()


@pytest.mark.parametrize("record", [
    {**KEPT, "extra": 1},
    {"run": KEPT["run"]},
    *({**KEPT, "gone_ms": value} for value in (-1, 1.5, True)),
    {**KEPT, "unanswered_ms": "0"},
    {**KEPT, "at_limit_ms": False},
    {**KEPT, "run": None},
    {**KEPT, "run": {**KEPT["run"], "pid": "396"}},
    {**KEPT, "run": {**KEPT["run"], "invocation_id": "not a uuid"}},
    {**KEPT, "run": {**KEPT["run"], "more": 1}},
    None,  # not JSON at all
])
def test_a_kept_run_that_cannot_be_read_never_stops_the_broker(tmp_path, monkeypatch, record):
    """The record only spares a reader the wait: one that cannot be read is nothing kept, and the
    first known turn writes it again. Mutation probe: let the restore raise -> the broker (and the
    app's cold start) dies at every start of the boot."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        if record is None:
            path = store.directory / f"{RUN_RECORD}.json"
            path.write_bytes(b"{not json")
            path.chmod(0o600)
        else:
            store.write(RUN_RECORD, record)
        running = running_app(396, 1)
        state["running"], state["launch"] = running, Launch(1, None, 0, running)
        loop.player = started_again(loop, state)
        assert loop.player.document["state"] == "cant_tell"
        loop.turn()
        assert RunRecord(store).kept == KeptRun(AppRunKey.of(running))
    finally:
        store.close()


def test_the_broker_keeps_its_boot_store_across_its_restarts():
    """The kept run and the effect journal live in the broker's RuntimeDirectory; without
    RuntimeDirectoryPreserve=yes systemd empties it at every restart of the unit, and a broker that
    starts again would lose when the Player died (issue #137). Mutation probe: drop the line."""
    lines = (REPO / "appliance/systemd/photo-wall-app-broker.service").read_text().splitlines()
    assert "RuntimeDirectory=photo-wall-app-broker" in lines
    assert "RuntimeDirectoryPreserve=yes" in lines
