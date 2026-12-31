"""Decision 0046: the Player's identity is checked in full when a decision rests on it, then held by
a pidfd, so neither a presented frame nor a broker turn starts a program while it runs.

Real child processes and real pidfds; only the full checks behind them (systemd's) are counted
stand-ins.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import UUID, uuid4

import pytest
from node.test_node_linux_adapters import store
from node.test_node_probe_broker import loop_for, turns
from test_node_boot import environment

from appliance.apps import broker_runner
from appliance.apps import process_linux as linux
from appliance.apps.broker import AppProcessDriver, AppUnitSettling, RunningApp
from appliance.apps.broker_runner import app_driver
from appliance.apps.held_run import HeldRunDriver
from appliance.apps.lifecycle_storage import primitive
from appliance.apps.player_state import UNANSWERED_WINDOW_MS, Answered
from appliance.apps.probe import AppRunKey
from appliance.apps.stop_linux import STOP_TIMEOUT_SECONDS
from appliance.display_host.granted_process import GrantedProcess
from appliance.display_host.weston import (
    CompositorPresentation,
    SurfaceGrant,
    WestonBackend,
    _surface,
)
from appliance.kernel import held_process
from appliance.kernel.held_process import HeldProcess
from appliance.kernel.probe_timing import MISS_LIMIT, PROBE_PERIOD_MS, STARTUP_BUDGET_MS
from appliance.process_identity import read_proc_start_ticks
from contracts.layers import PlayerWord
from contracts.node_protocol import NodeProcessIdentity

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="pidfd is Linux only")
OUTPUT = "HDMI-A-1"
UID = 10004


def open_descriptors() -> int:
    return len(os.listdir("/proc/self/fd"))


class Child:
    """A process that runs until `end`, as the Player does."""

    def __init__(self) -> None:
        self.process = subprocess.Popen(["/bin/sleep", "60"])
        self.identity = NodeProcessIdentity(self.process.pid, self.ticks(), uuid4())

    def ticks(self) -> int:
        found = read_proc_start_ticks(Path("/proc"), self.process.pid)
        assert found is not None
        return found

    def end(self, *, reap: bool = True) -> None:
        self.process.kill()
        if reap:
            self.process.wait()
        else:
            os.waitid(os.P_PID, self.process.pid, os.WEXITED | os.WNOWAIT)


@pytest.fixture
def child():
    made = Child()
    yield made
    made.end()


@pytest.mark.parametrize("reap", [True, False])
def test_a_held_process_runs_until_it_ends(child, reap):
    """Ended is ended, reaped or not. Mutation probe: read the pid's /proc entry instead -> the one
    not reaped still "runs"."""
    held = HeldProcess.open(child.process.pid)
    assert held is not None and held.running() and held.running()
    child.end(reap=reap)
    assert not held.running()
    held.close()
    held.close()
    assert not held.running()


def test_a_pid_nobody_has_is_not_held(child, caplog):
    child.end()
    assert HeldProcess.open(child.process.pid) is None
    assert not caplog.records                               # no fault


# -- Display ------------------------------------------------------------------------------------


class Checks:
    """`verify_process`'s stand-in: how often it was asked, and its answer."""

    def __init__(self) -> None:
        self.asked, self.answer = 0, True

    def __call__(self, grant: SurfaceGrant) -> bool:
        self.asked += 1
        return self.answer


class Shell:
    """The shell's end of the control socket: it accepts every request and presents frames."""

    def __init__(self, identity: NodeProcessIdentity) -> None:
        self.ours, self.theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.boot, incarnation = uuid4(), uuid4()
        self.output = {"kernel_boot_id": str(self.boot), "display_host_incarnation": str(incarnation),
                       "output_id": OUTPUT, "connection_generation": 1, "mode_generation": 1}
        self.identity = {"output": self.output, "app_epoch": 1, "binding_generation": 1,
                         "config_revision": 1, "frame_id": "frame-1",
                         "process": {"pid": identity.pid, "start_ticks": identity.start_ticks,
                                     "invocation_id": str(identity.invocation_id)}}
        self.send({"event": "hello", "protocol": 1, "boot_id": str(self.boot),
                   "incarnation_id": str(incarnation)})
        self.send({"event": "output", "output": self.output, "connected": True, "power": "on"})

    def send(self, value: dict) -> None:
        self.theirs.send(json.dumps(value).encode())

    def present(self, grant_id: UUID, number: int) -> None:
        self.send({"event": "presented", "identity": self.identity, "grant_id": str(grant_id),
                   "buffer_id": f"buffer-{number}", "frame_tag": f"frame-{number}",
                   "observed_monotonic_ms": 1000 + number, "picture_change": None})


@pytest.fixture
def display(child):
    shell, checks = Shell(child.identity), Checks()
    granted = GrantedProcess(checks)
    with shell.ours, shell.theirs:
        backend = WestonBackend(shell.ours, display_uid=os.getuid(), compositor_pid=os.getpid(),
                                verify_process=granted.verify, process_alive=granted.alive)
        backend.initialize()
        backend.dispatch()
        yield backend, shell, checks, SurfaceGrant(_surface(shell.identity), UID, True)


def test_a_hundred_presented_frames_ask_for_no_full_check(display):
    """The heat: 30 frames a second were 60 `systemctl` starts a second. Mutation probe: verify each
    presented frame in full -> 101 checks."""
    backend, shell, checks, grant = display
    grant_id = backend.allow(grant)
    assert checks.asked == 1
    backend.candidate = lambda surface: None                # the shell takes it
    backend.host.offer(grant.surface)
    before = open_descriptors()
    for number in range(100):
        shell.present(grant_id, number)
        assert isinstance(backend.dispatch(), CompositorPresentation)
    assert checks.asked == 1 and open_descriptors() == before


def test_a_frame_of_a_process_that_ended_is_no_presentation(display, child):
    """What the per-frame check is for: a `presented` event read after its process ended counts for
    nothing, and the Output's process is told gone."""
    backend, shell, checks, grant = display
    grant_id = backend.allow(grant)
    exited = []
    backend.host.process_exited = exited.append
    child.end()
    shell.present(grant_id, 1)
    assert backend.dispatch() is None and exited == [grant.surface.process]
    assert checks.asked == 1


def test_a_refused_process_is_granted_nothing_and_not_held(display):
    backend, _shell, checks, grant = display
    before = open_descriptors()
    checks.answer = False
    with pytest.raises(ValueError, match="^display_process_not_verified$"):
        backend.allow(grant)
    assert backend.grants == {} and open_descriptors() == before


@pytest.mark.parametrize(("decide", "refusal"), [
    (lambda backend, grant: backend.allow(grant), "display_process_not_verified"),
    (lambda backend, grant: backend.candidate(grant.surface), "display_grant_stale"),
    (lambda backend, grant: backend.revise(grant.surface, uuid4(), ttl_ms=1000), "revision_process_stale"),
    (lambda backend, grant: backend.release_diagnostic(grant.surface, "buffer-1", uuid4()), "display_grant_stale"),
], ids=["grant", "candidate", "revision", "release"])
def test_a_decision_is_never_made_on_the_hold_alone(display, decide, refusal):
    """The process still runs and is held, and systemd no longer vouches for it. Mutation probe: ask
    `process_alive` in any one of the four -> it is not refused."""
    backend, _shell, checks, grant = display
    backend.allow(grant)
    checks.answer = False
    with pytest.raises(ValueError, match=f"^{refusal}$"):
        decide(backend, grant)
    assert checks.asked == 2


def test_a_process_is_held_from_before_its_check(child):
    """It ends, its pid free for another, just as its check passes: refused. Mutation probe: open the
    hold after the check -> granted."""
    asked = []

    def check(grant):
        asked.append(grant)
        child.end()
        return True
    granted = GrantedProcess(check)
    grant = SurfaceGrant(_surface(Shell(child.identity).identity), UID, True)
    assert not granted.verify(grant) and len(asked) == 1


def test_a_process_that_ended_and_is_not_reaped_is_granted_nothing(child):
    """It still has its pid, start time and main process. Mutation probe: answer the check alone ->
    an Output is offered back to a dead Player."""
    child.end(reap=False)
    assert not GrantedProcess(Checks()).verify(SurfaceGrant(_surface(Shell(child.identity).identity), UID, True))



def test_decisions_leave_one_descriptor_open(child):
    """Mutation probe: keep the hold a new one replaces -> 20 more descriptors."""
    granted = GrantedProcess(Checks())
    grant = SurfaceGrant(_surface(Shell(child.identity).identity), UID, True)
    assert granted.verify(grant)
    before = open_descriptors()
    assert all(granted.verify(grant) for _ in range(20))
    assert open_descriptors() == before


def test_every_decision_is_checked_in_full_and_a_refusal_drops_the_hold(child):
    """Mutation probe: answer `verify` from the hold -> the second refusal passes."""
    checks = Checks()
    granted = GrantedProcess(checks)
    grant = SurfaceGrant(_surface(Shell(child.identity).identity), UID, True)
    assert granted.verify(grant) and granted.verify(grant) and checks.asked == 2
    checks.answer = False
    assert not granted.verify(grant) and not granted.alive(grant)
    assert checks.asked == 4                                # nothing held: asked in full


def test_another_process_or_user_is_checked_in_full(child):
    """A hold answers only for whom it was made."""
    checks = Checks()
    granted = GrantedProcess(checks)
    surface = _surface(Shell(child.identity).identity)
    assert granted.verify(SurfaceGrant(surface, UID, True))
    checks.answer = False
    assert not granted.alive(SurfaceGrant(surface, UID + 1, True)) and checks.asked == 2
    checks.answer = True
    assert granted.verify(SurfaceGrant(surface, UID, True))
    checks.answer = False
    other = Child()
    try:
        # Mutation probe: match the user alone -> the held process answers for the other one.
        assert not granted.alive(SurfaceGrant(_surface(Shell(other.identity).identity), UID, True))
        assert checks.asked == 4
    finally:
        other.end()


def test_a_process_that_cannot_be_held_is_checked_in_full_each_time(child, monkeypatch, caplog):
    def refuse(pid):
        raise OSError("no pidfd")
    monkeypatch.setattr(os, "pidfd_open", refuse)
    monkeypatch.setattr(held_process, "_told", set())
    checks = Checks()
    granted = GrantedProcess(checks)
    grant = SurfaceGrant(_surface(Shell(child.identity).identity), UID, True)
    assert granted.verify(grant) and granted.alive(grant) and granted.alive(grant)
    assert checks.asked == 3
    assert [record.getMessage() for record in caplog.records].count(
        "a process cannot be held (no pidfd); it is checked in full each time") == 1


# -- The app broker -----------------------------------------------------------------------------


class Driver:
    """The driver behind the hold: `looks` counts its full looks."""

    def __init__(self, found: RunningApp | None) -> None:
        self.found: RunningApp | Exception | None = found
        self.looks = 0

    def current(self) -> RunningApp | None:
        self.looks += 1
        if isinstance(self.found, Exception):
            raise self.found
        return self.found

    def launched(self) -> None:
        return None


def running(child: Child, epoch: int = 1) -> RunningApp:
    return RunningApp(environment("a"), child.identity, epoch, uuid4())


def test_a_running_app_is_looked_at_in_full_once(child):
    """Mutation probe: always ask the inner driver -> 100 looks."""
    inner = Driver(running(child))
    driver = HeldRunDriver(inner)
    before = open_descriptors()
    assert [driver.current() for _ in range(100)] == [inner.found] * 100
    assert inner.looks == 1 and open_descriptors() == before + 1


def test_an_app_that_ended_is_looked_at_in_full_until_it_runs_again(child):
    first = running(child)
    inner = Driver(first)
    driver = HeldRunDriver(inner)
    before = open_descriptors()
    assert driver.current() == first
    inner.found = AppUnitSettling("deactivating")
    assert driver.current() == first                       # stopping, and still running
    child.end()
    with pytest.raises(AppUnitSettling):
        driver.current()
    inner.found = None
    assert driver.current() is None and driver.current() is None
    assert inner.looks == 4 and open_descriptors() == before
    after = Child()
    try:
        inner.found = running(after, epoch=2)
        assert driver.current() == driver.current() == inner.found and inner.looks == 5
    finally:
        after.end()


def test_a_pid_taken_by_another_process_is_not_held(child):
    """The run the look found ended and its pid was taken before the hold. Mutation probe: hold
    without reading the start time again -> one look."""
    found = running(child)
    process = found.process
    stale = RunningApp(found.environment, NodeProcessIdentity(process.pid, process.start_ticks - 1,
                                                              process.invocation_id), 1, found.operation_id)
    inner = Driver(stale)
    driver = HeldRunDriver(inner)
    before = open_descriptors()
    driver.current()
    driver.current()
    assert inner.looks == 2 and open_descriptors() == before


def test_a_process_that_outlives_its_unit_is_still_the_run(child):
    """systemd gave the unit up with its process stuck in the kernel: the accepted difference."""
    inner = Driver(running(child))
    driver = HeldRunDriver(inner)
    first = driver.current()
    inner.found = None
    assert driver.current() == first
    child.end()
    assert driver.current() is None


def test_the_brokers_loop_starts_no_program_while_the_app_runs(child, tmp_path, monkeypatch):
    """`app_driver`, over the real systemd driver: a run is shown twice by
    its one full look, and never again. Mutation probe: `app_driver` without the hold -> 200 shows."""
    run, group = running(child), f"/photowallapp.slice/{linux.UNIT}"
    roots = Path("/run/photo-wall-node-storage/app-roots")
    rows = dict(LoadState="loaded", ActiveState="active", SubState="running", MainPID=str(run.process.pid),
                InvocationID=str(run.process.invocation_id), ControlGroup=group,
                RootDirectory=str(roots / run.environment.environment_sha256 / "rootfs"))
    shows = []
    monkeypatch.setattr(linux, "systemctl_show", lambda unit: shows.append(unit) or dict(rows))
    monkeypatch.setattr(linux, "process_root_matches", lambda *args: True)
    monkeypatch.setattr(linux.Path, "read_text", lambda path: f"0::{group}\n")     # /proc/<pid>/cgroup
    boot = store(tmp_path / "broker", uuid4())
    try:
        boot.write("launch", {"environment": primitive(run.environment), "operation_id": str(run.operation_id),
                              "epoch": 1, "running": primitive(run), "display": None, "started_ms": 0})
        driver = app_driver(boot, base_abi="base-v2", graphics_abi="graphics-v2", plugin_abi="plugins-v2")
        assert all(driver.current() == run for _ in range(100))
        assert len(shows) == 2
    finally:
        boot.close()


def test_the_broker_is_built_on_the_held_run(tmp_path, monkeypatch):
    """`main` itself. Mutation probes: give the broker, the listener or the loop systemd's driver
    without the hold, or the loop a `look_again` that does nothing."""
    boot, given = uuid4(), {}

    class Built(Exception):
        pass

    def broker(**parts):
        given["broker"] = parts["driver"]
        return SimpleNamespace(journal=SimpleNamespace(current=lambda: None))

    def listener(driver, path, *, probes):
        given["listener"] = driver
        return SimpleNamespace(close=lambda: None)

    def loop(**parts):
        given.update(loop=parts["driver"], look_again=parts["look_again"])
        raise Built
    quiet = SimpleNamespace(start=lambda: None, stop=lambda: None, close=lambda: None)
    config = tmp_path / "cold.json"
    config.write_text(json.dumps({"boot_id": str(boot), "offer_id": str(uuid4()), "operation_id": str(uuid4()),
                                  "environment": primitive(environment("a")), "base_abi": "base-v2",
                                  "graphics_abi": "graphics-v2", "plugin_abi": "plugins-v2"}))
    monkeypatch.setattr(sys, "argv", ["app-broker", "--config", str(config)])
    monkeypatch.setattr(Path, "lstat", lambda path: SimpleNamespace(st_uid=0, st_mode=0o100600))
    for name, value in {
        "boot_id": lambda: boot, "BootStore": lambda *args, **kwargs: quiet, "FileEffectJournal": lambda store: None,
        "AppEffectBroker": broker, "ProbeListener": listener, "ProbeThread": lambda *args, **kwargs: quiet,
        "apps_session": lambda *args: quiet, "BusPlayerLine": lambda session: SimpleNamespace(state=None),
        "player_statement": lambda *args, **kwargs: None, "feed_listener": lambda *args: quiet, "BrokerLoop": loop,
    }.items():
        monkeypatch.setattr(broker_runner, name, value)
    with pytest.raises(Built):
        broker_runner.main()
    held = given["broker"]
    assert type(held) is HeldRunDriver and given["listener"] is held and given["loop"] is held
    assert given["look_again"] == held.look_again


def test_an_app_that_stops_answering_is_looked_at_in_full_again(child, tmp_path, monkeypatch):
    """The real loop, judge and probe thread. The unit is given up with its process stuck in the
    kernel: once the Player reads Not responding the broker sees that no run is left, as it would
    without the hold, so that the exit is not first seen later, under another Weston (issue #125).
    Mutation probe: never ask the driver to look again -> the run is current for good."""
    run = running(child)
    loop, _feed, _driver, _running, boot = loop_for(tmp_path, monkeypatch, running=run)
    inner = Driver(run)
    held = HeldRunDriver(inner)
    loop.driver, loop.look_again = held, held.look_again
    told = []
    loop.display.tell = told.append
    try:
        turns(loop, 1)
        inner.found = None                                  # systemd gave the unit up
        for _ in range(200):
            turns(loop, 1)
            if told[-1] is None:
                break
        assert told[0] is not None and told[-1] is None and held.current() is None
        assert child.process.poll() is None                 # and it still runs
    finally:
        loop.probes.close()
        boot.close()


def test_a_killed_app_reads_not_responding_before_systemd_can_give_its_unit_up():
    """A process past SIGKILL answers no ping, and systemd waits another stop timeout before it gives
    the unit up. So full looks are back before a held run could hide that."""
    unanswered = max((MISS_LIMIT + 1) * PROBE_PERIOD_MS, STARTUP_BUDGET_MS + PROBE_PERIOD_MS)
    assert unanswered + UNANSWERED_WINDOW_MS < STOP_TIMEOUT_SECONDS * 1000


@pytest.mark.parametrize("word", list(PlayerWord))
def test_only_a_running_player_is_not_looked_at_in_full_again(word, child, tmp_path, monkeypatch):
    """Mutation probe: ask again for Not responding alone."""
    loop, _feed, _driver, _running, boot = loop_for(tmp_path, monkeypatch, running=running(child))
    asked = []
    loop.look_again = lambda: asked.append(True)
    stated = loop.player.state()
    monkeypatch.setattr(loop.player, "state", lambda: stated.model_copy(update={"state": word}))
    try:
        loop.turn()
        assert bool(asked) is (word is not PlayerWord.RUNNING)
    finally:
        loop.probes.close()
        boot.close()


def test_a_running_player_is_never_looked_at_in_full_again_by_the_loop(child, tmp_path, monkeypatch):
    """Mutation probe: ask again whatever the word -> a full look every turn."""
    run = running(child)
    loop, _feed, _driver, _running, boot = loop_for(tmp_path, monkeypatch, running=run)
    inner = Driver(run)
    held = HeldRunDriver(inner)
    loop.driver, loop.look_again = held, held.look_again
    try:
        loop.turn()
        loop.heard.put(Answered(AppRunKey.of(run)))
        loop.turn()
        looks = inner.looks
        for _ in range(50):
            loop.turn()
        assert inner.looks <= looks + 1
    finally:
        loop.probes.close()
        boot.close()


def test_every_other_call_is_the_inner_drivers():
    inner = Mock(spec=AppProcessDriver)
    driver = HeldRunDriver(inner)
    names = [name for name in vars(AppProcessDriver) if not name.startswith("_") and name != "current"]
    given = {"verify": ("e",), "select": ("e",), "start": ("e", "o")}
    assert len(names) == 9
    for name in names:
        answer = getattr(driver, name)(*given.get(name, ()))
        assert inner.method_calls[-1] == getattr(call, name)(*given.get(name, ()))
        if name not in ("stop", "stop_foreign", "select"):
            assert answer is getattr(inner, name).return_value, name
    assert len(inner.method_calls) == len(names)


def test_the_start_time_is_read_again_once_held(child, tmp_path, monkeypatch):
    """The pid changes hands between the look and the hold. Mutation probe: read the start time
    before opening -> the newcomer is held as the run."""
    pid, ticks = child.process.pid, child.identity.start_ticks
    stat = tmp_path / str(pid) / "stat"
    stat.parent.mkdir()

    def birth(value):
        stat.write_text(f"{pid} (x) S " + " ".join(["1"] * 18 + [str(value)] + ["0"] * 5))
    birth(ticks)
    opened = HeldProcess.open

    def changes_hands(number):
        birth(ticks + 1)
        return opened(number)
    monkeypatch.setattr(HeldProcess, "open", changes_hands)
    inner = Driver(running(child))
    driver = HeldRunDriver(inner, proc=tmp_path)
    driver.current()
    driver.current()
    assert inner.looks == 2


def test_an_app_that_cannot_be_held_is_looked_at_in_full_each_time(child, monkeypatch):
    monkeypatch.setattr(HeldProcess, "open", lambda pid: None)
    inner = Driver(running(child))
    driver = HeldRunDriver(inner)
    assert driver.current() == driver.current() == inner.found and inner.looks == 2


def test_the_same_pid_with_another_start_time_is_another_process(child):
    checks = Checks()
    granted = GrantedProcess(checks)
    surface = _surface(Shell(child.identity).identity)
    assert granted.verify(SurfaceGrant(surface, UID, True))
    checks.answer = False
    other = replace(surface, process=replace(surface.process, start_ticks=surface.process.start_ticks + 1))
    assert not granted.alive(SurfaceGrant(other, UID, True)) and checks.asked == 2


def test_a_handoff_of_a_process_that_ended_releases_nothing(display, child):
    """Mutation probe: check `presented` alone."""
    backend, shell, _checks, grant = display
    grant_id, exited = backend.allow(grant), []
    backend.host.process_exited = exited.append
    child.end()
    shell.send({"event": "handoff_presented", "identity": shell.identity, "grant_id": str(grant_id),
                "handoff_id": str(uuid4())})
    assert backend.dispatch() is None and exited == [grant.surface.process]
