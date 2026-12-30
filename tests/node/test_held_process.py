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
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from node.test_node_linux_adapters import store
from test_node_boot import environment

from appliance.apps import broker_runner
from appliance.apps import process_linux as linux
from appliance.apps.broker import AppUnitSettling, RunningApp
from appliance.apps.broker_runner import app_driver
from appliance.apps.held_run import HeldRunDriver
from appliance.apps.lifecycle_storage import primitive
from appliance.display_host.granted_process import GrantedProcess
from appliance.display_host.weston import (
    CompositorPresentation,
    SurfaceGrant,
    WestonBackend,
    _surface,
)
from appliance.kernel import held_process
from appliance.kernel.held_process import HeldProcess
from appliance.process_identity import read_proc_start_ticks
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


def test_a_pid_nobody_has_is_not_held(child):
    child.end()
    assert HeldProcess.open(child.process.pid) is None
    assert HeldProcess.open(0) is None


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
    """It ends, its pid free for another, just as its check passes. Mutation probe: open the hold
    after the check -> nothing is held, and the next frame asks for a second full check."""
    asked = []

    def check(grant):
        asked.append(grant)
        child.end()
        return True
    granted = GrantedProcess(check)
    grant = SurfaceGrant(_surface(Shell(child.identity).identity), UID, True)
    assert granted.verify(grant) and not granted.alive(grant)
    assert len(asked) == 1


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
    """`main` itself. Mutation probe: give the broker systemd's driver without the hold."""
    boot, built = uuid4(), []

    class Built(Exception):
        pass

    def broker(**parts):
        built.append(parts["driver"])
        raise Built
    config = tmp_path / "cold.json"
    config.write_text(json.dumps({"boot_id": str(boot), "offer_id": str(uuid4()), "operation_id": str(uuid4()),
                                  "environment": primitive(environment("a")), "base_abi": "base-v2",
                                  "graphics_abi": "graphics-v2", "plugin_abi": "plugins-v2"}))
    monkeypatch.setattr(sys, "argv", ["app-broker", "--config", str(config)])
    monkeypatch.setattr(Path, "lstat", lambda path: SimpleNamespace(st_uid=0, st_mode=0o100600))
    monkeypatch.setattr(broker_runner, "boot_id", lambda: boot)
    monkeypatch.setattr(broker_runner, "BootStore", lambda *args, **kwargs: None)
    monkeypatch.setattr(broker_runner, "FileEffectJournal", lambda store: None)
    monkeypatch.setattr(broker_runner, "AppEffectBroker", broker)
    with pytest.raises(Built):
        broker_runner.main()
    assert type(built[0]) is HeldRunDriver
