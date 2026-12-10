"""The broker's main loop keeps each app run's state (started, or gone and since when) for every
read of its feed, and samples its open files, for the health judge (1b P1b;
`appliance.kernel.app_facts`), and tells Display the current run (decision 0034, S4b part 4). The
broker speaks to no Central (S4c)."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from node.apps.test_app_descriptors import proc_tree
from node.test_node_linux_adapters import store as boot_store
from support.repo import REPO
from test_node_boot import environment

from appliance.apps import broker_runner
from appliance.apps.broker import Launch, RunningApp
from appliance.apps.broker_runner import BrokerLoop, RunFacts, answer_broker_feed
from appliance.apps.descriptors import DESCRIPTOR_SAMPLE_MS
from appliance.apps.probe import AppRunKey
from appliance.feed import Feed
from appliance.kernel.app_facts import APP_DESCRIPTORS, APP_RUN_STATE
from contracts.node_protocol import NodeProcessIdentity

TICKS = 31751781


def running_app(pid: int, epoch: int) -> RunningApp:
    return RunningApp(environment("a"), NodeProcessIdentity(pid, TICKS + pid, uuid4()), epoch, uuid4())


def broker_loop(tmp_path, monkeypatch):
    """One BrokerLoop over fakes and a fake /proc: `state["running"]` is each turn's app run and
    `state["ms"]` the loop's clock."""
    monkeypatch.setattr(broker_runner, "boottime_ms", lambda: 1000)
    store = boot_store(tmp_path / "broker", uuid4())
    state = {"running": None, "ms": 0}
    feed = Feed(512)
    told: list[AppRunKey | None] = []
    probes = SimpleNamespace(check=lambda: None, publish_run=lambda run: None, feed=feed)
    loop = BrokerLoop(broker=SimpleNamespace(reconcile=lambda: None), store=store,
                      driver=SimpleNamespace(current=lambda: state["running"], launched=lambda: None),
                      listener=SimpleNamespace(serve_one=lambda: None),
                      probes=probes, feeds=SimpleNamespace(serve=lambda: None),
                      display=SimpleNamespace(tell=lambda run: told.append(run) or True),
                      clock=lambda: state["ms"], proc=tmp_path / "proc")
    loop.told = told
    return loop, feed, state, store


def facts(feed, *kinds):
    return [(event.kind, event.value) for event in feed.read(0, incarnation=None, limit=64).events
            if event.kind in kinds]


def test_the_run_state_follows_each_run_and_keeps_its_first_exit_time(tmp_path, monkeypatch):
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        first, second = running_app(396, 1), running_app(397, 2)
        launch = {"run": None}  # the driver's launch record names the last run a turn saw; it outlives it
        loop.driver.launched = lambda: None if launch["run"] is None else Launch(launch["run"].app_epoch, None, 0,
                                                                                 launch["run"])
        seen = []
        for ms, running in enumerate((None, first, first, first, None, None, second, second)):
            state["running"], state["ms"] = running, ms * 1000
            launch["run"] = running or launch["run"]
            loop.turn()
            seen.append(answer_broker_feed(feed, loop.facts, {"after": 0})[APP_RUN_STATE])
        one, two = AppRunKey.of(first).document(), AppRunKey.of(second).document()
        assert seen == [None, *[{"run": one, "exited_ms": None}] * 3, *[{"run": one, "exited_ms": 4000}] * 2,
                        *[{"run": two, "exited_ms": None}] * 2]
        state["running"] = running_app(398, 3)  # one turn sees the run replaced outright
        loop.turn()
        three = AppRunKey.of(state["running"]).document()
        assert loop.facts.document() == {"run": three, "exited_ms": None}
        assert facts(feed, APP_RUN_STATE) == []  # never an event: the state rides every page
    finally:
        store.close()


def test_a_broker_that_starts_again_keeps_the_run_state(tmp_path, monkeypatch):
    """Issue #137: the state lives in the broker's boot store, so a new broker (a new loop and
    feed over the same store) hands out the same run and its first exit time. Mutation probe:
    keep the state in memory alone -> None after the restart."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running = running_app(396, 1)
        loop.driver.launched = lambda: Launch(1, None, 0, running)  # the record outlives the run
        for ms, current in ((0, running), (1000, None)):
            state["running"], state["ms"] = current, ms
            loop.turn()
        again = BrokerLoop(broker=loop.broker, store=store, driver=loop.driver, listener=loop.listener,
                           probes=SimpleNamespace(check=lambda: None, publish_run=lambda run: None, feed=Feed(512)),
                           feeds=loop.feeds, display=loop.display, clock=lambda: state["ms"], proc=loop.proc)
        kept = {"run": AppRunKey.of(running).document(), "exited_ms": 1000}
        assert again.facts.document() == kept
        state["ms"] = 60_000
        again.turn()
        assert again.facts.document() == kept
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
    try:
        running = running_app(396, 1)
        proc_tree(loop.proc, 396, TICKS + 396, open_files=12)
        state["running"] = running
        for ms in range(0, 2 * DESCRIPTOR_SAMPLE_MS + 1, 1000):  # a turn each second
            state["ms"] = ms
            loop.turn()
        run = AppRunKey.of(running).document()
        assert facts(feed, APP_DESCRIPTORS) == [
            (APP_DESCRIPTORS, {"run": run, "open": 12, "soft_limit": 1024})] * 3
    finally:
        store.close()


def test_a_pid_now_naming_another_process_is_not_sampled(tmp_path, monkeypatch):
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        proc_tree(loop.proc, 396, TICKS + 1, open_files=12)  # pid 396 was reused
        state["running"] = running_app(396, 1)
        loop.turn()
        state["ms"] = DESCRIPTOR_SAMPLE_MS
        loop.turn()
        assert facts(feed, APP_DESCRIPTORS) == []
        assert loop.facts.document()["exited_ms"] is None  # the run started; only its open files are not sampled
    finally:
        store.close()


def test_a_frozen_run_and_a_dead_one_state_nothing_more(tmp_path, monkeypatch):
    """Issue #125 (CI's PID1 `dark` leg, 2026-11-19): a run that stays current (frozen by SIGSTOP)
    or stays down changes nothing, however long it holds: the state its page carries keeps the
    first exit's time. Mutation probe: restate the exit on every turn -> its time moves."""
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running = running_app(396, 1)
        loop.driver.launched = lambda: Launch(1, None, 0, running)  # the record outlives the run
        run = AppRunKey.of(running).document()
        state["running"] = running
        for ms in range(0, 120_000, 1000):  # two minutes of turns, one a second
            state["ms"] = ms
            loop.turn()
        page = answer_broker_feed(feed, loop.facts, {"after": 0})
        assert page[APP_RUN_STATE] == {"run": run, "exited_ms": None}
        state["running"] = None
        for ms in range(120_000, 240_000, 1000):
            state["ms"] = ms
            loop.turn()
        page = answer_broker_feed(feed, loop.facts, {"after": 0})
        assert page[APP_RUN_STATE] == {"run": run, "exited_ms": 120_000}
    finally:
        store.close()


def test_an_unreadable_launch_record_keeps_the_run_and_its_first_exit_time(tmp_path, monkeypatch):
    """A turn whose launch record cannot be read is no news: the run stays named and its first
    exit's time stays, through the glitch and after it (issue #137). Mutation probe: read an
    unreadable record as no launch -> the exit is stamped again at the later turn."""
    loop, feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running = running_app(396, 1)
        record = {"readable": True}

        def launched():
            if not record["readable"]:
                raise OSError("launch record unreadable")
            return Launch(1, None, 0, running)

        loop.driver.launched = launched
        kept = {"run": AppRunKey.of(running).document(), "exited_ms": 1000}
        for ms, current, readable in ((0, running, True), (1000, None, True), (2000, None, False),
                                      (3000, None, True)):
            state["running"], state["ms"], record["readable"] = current, ms, readable
            loop.turn()
            if ms >= 1000:
                assert answer_broker_feed(feed, loop.facts, {"after": 0})[APP_RUN_STATE] == kept
        assert RunFacts(store).document() == kept  # what a broker that starts again hands out
    finally:
        store.close()


def test_a_run_found_current_again_takes_its_exit_back(tmp_path, monkeypatch):
    """One turn that briefly finds no current run, then the same run again: the run is not gone,
    so no reader (nor a judge that starts again) is told it is. Mutation probe: keep the exit time
    while the same run stays current -> exited_ms 1000."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        running = running_app(396, 1)
        loop.driver.launched = lambda: Launch(1, None, 0, running)
        for ms, current in ((0, running), (1000, None), (2000, running)):
            state["running"], state["ms"] = current, ms
            loop.turn()
        alive = {"run": AppRunKey.of(running).document(), "exited_ms": None}
        assert loop.facts.document() == alive and RunFacts(store).document() == alive
    finally:
        store.close()


def test_the_run_state_is_written_only_when_it_changes(tmp_path, monkeypatch):
    """Mutation probe: write the record on every turn -> one write per turn."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        written = []
        write = store.write
        monkeypatch.setattr(store, "write", lambda name, value: written.append(name) or write(name, value))
        running = running_app(396, 1)
        loop.driver.launched = lambda: Launch(1, None, 0, running)
        for ms, current in enumerate((running,) * 5 + (None,) * 5):
            state["running"], state["ms"] = current, ms * 1000
            loop.turn()
        assert written == [broker_runner.RUN_STATE_RECORD] * 2  # started, then gone
    finally:
        store.close()


RUN_DOCUMENT = AppRunKey(uuid4(), 396, TICKS, 1).document()


@pytest.mark.parametrize("record", [
    {"state": {"run": RUN_DOCUMENT, "exited_ms": None}, "extra": 1},
    {"state": {"run": RUN_DOCUMENT}},
    {"state": {"run": RUN_DOCUMENT, "exited_ms": -1}},
    {"state": {"run": RUN_DOCUMENT, "exited_ms": 1.5}},
    {"state": {"run": RUN_DOCUMENT, "exited_ms": True}},
    {"state": {"run": {**RUN_DOCUMENT, "pid": "396"}, "exited_ms": None}},
    {"state": {"run": {**RUN_DOCUMENT, "invocation_id": "not a uuid"}, "exited_ms": None}},
    {"state": {"run": {**RUN_DOCUMENT, "more": 1}, "exited_ms": None}},
    None,  # not JSON at all
])
def test_a_kept_run_state_that_cannot_be_read_never_stops_the_broker(tmp_path, monkeypatch, record):
    """The record only spares a judge the wait: one that cannot be read is no state, and the first
    known turn writes the state again from the launch record. Mutation probe: let the restore
    raise -> the broker (and the app's cold start) dies at every start of the boot."""
    loop, _feed, state, store = broker_loop(tmp_path, monkeypatch)
    try:
        if record is None:
            path = store.directory / f"{broker_runner.RUN_STATE_RECORD}.json"
            path.write_bytes(b"{not json")
            path.chmod(0o600)
        else:
            store.write(broker_runner.RUN_STATE_RECORD, record)
        facts = RunFacts(store)
        assert facts.document() is None
        running = running_app(396, 1)
        loop.facts = facts
        loop.driver.launched = lambda: Launch(1, None, 0, running)
        state["running"] = running
        loop.turn()
        assert RunFacts(store).document() == {"run": AppRunKey.of(running).document(), "exited_ms": None}
    finally:
        store.close()


def test_the_broker_keeps_its_boot_store_across_its_restarts():
    """The run state and the effect journal live in the broker's RuntimeDirectory; without
    RuntimeDirectoryPreserve=yes systemd empties it at every restart of the unit, and a broker
    that starts again would lose the first exit's time (issue #137). Mutation probe: drop the
    line -> fails."""
    lines = (REPO / "appliance/systemd/photo-wall-app-broker.service").read_text().splitlines()
    assert "RuntimeDirectory=photo-wall-app-broker" in lines
    assert "RuntimeDirectoryPreserve=yes" in lines
