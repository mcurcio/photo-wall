"""A start that Display's own Weston restart cuts short belongs to that restart: it is started
again under the new Weston, exactly once, and never by anything else (issue #125, decision 0036).

Seen on the test Pi (2026-12-11 21:02 UTC, a start with no screen): photo-wall-display-signal.service
queued its Weston restart as the broker made the boot's cold start; the Player ran 37 ms, stopped
with that Weston (StopPropagatedFrom=), and the start's look never saw it, so the cold start raised
and was journalled `effect_unknown`, a state `reconcile` never offers to `start_for_display`. The new
Weston came up and nothing started the Player for the rest of the boot.

The real BrokerLoop runs the real AppEffectBroker over the real SystemdAppProcessDriver, its
`start` included; only PID1 is scripted (`Pid1`: `systemctl show`, `systemd-run`, a propagated stop,
Display's mark as photo-wall-display-signal.service writes it) with /proc and the spawn's clock.
"""
from __future__ import annotations

import subprocess
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from node.test_node_linux_adapters import store as boot_store
from node.test_node_probe_broker import BOOT, loop_for
from test_node_boot import environment

from appliance.apps import process_linux as linux
from appliance.apps.broker import AppEffectBroker, ColdStart
from appliance.apps.lifecycle_storage import FileEffectJournal
from appliance.kernel.boot_stage import run_stage
from appliance.kernel.node_start import NodeStart
from contracts.layers import PlayerStopped, PlayerWord

GROUP = "/photowallapp.slice/" + linux.UNIT
WESTON_1, WESTON_2, WESTON_3 = (str(UUID(int=n)) for n in (0xA1, 0xB2, 0xC3))
GONE = dict(LoadState="not-found", ActiveState="inactive", SubState="dead", MainPID="0", InvocationID="",
            ControlGroup="", RootDirectory="")


class Pid1:
    """PID1 as the driver sees it: the display unit, the Player's transient unit, its processes,
    and Display's purposeful restart (the mark written, then the restart queued and the Player
    stopped with its Weston). `on_spawn` runs inside `systemd-run`, after the Player's process
    began: the spawn's race is scripted there."""

    def __init__(self, driver, mark) -> None:
        self.driver, self.mark = driver, mark
        self.display = dict(ActiveState="active", InvocationID=WESTON_1, Job="")
        self.player = dict(GONE)
        self.ticks: dict[int, int] = {}
        self.spawns: list[str | None] = []      # the Weston up (settled) at each spawn
        self.on_spawn = lambda: None
        self.on_display = lambda: None          # runs as the display unit is read, before its answer
        self.pid = 400

    def show(self, unit, properties=linux.APP_PROPERTIES):
        if unit == linux.DISPLAY_UNIT:
            self.on_display()
            return {key: self.display[key] for key in properties}
        return dict(self.player)

    def run(self, command, **kwargs):
        if command[0] == "/usr/bin/systemd-run":
            self.spawn(command)
        return subprocess.CompletedProcess(command, 0, "\n", "")   # `systemctl show --property=Job`

    def spawn(self, command) -> None:
        if self.display["Job"]:                 # After=: the start waits out Weston's restart
            self.weston_up(self.next_weston)
        self.pid += 1
        root = next(value for value in command if value.startswith("RootDirectory=")).split("=", 1)[1]
        self.player = dict(LoadState="loaded", ActiveState="active", SubState="running", MainPID=str(self.pid),
                           InvocationID=str(uuid4()), ControlGroup=GROUP, RootDirectory=root)
        self.ticks[self.pid] = 5000 + self.pid
        (self.driver.proc / str(self.pid)).mkdir(parents=True, exist_ok=True)
        (self.driver.proc / str(self.pid) / "cgroup").write_text(f"0::{GROUP}\n")
        self.spawns.append(self.display["InvocationID"])
        self.on_spawn()

    def restart_on_purpose(self, then: str) -> None:
        """photo-wall-display-signal.service: the mark names the Weston up now, the restart is queued,
        and Weston's stop is propagated to the Player, which --collect unloads."""
        self.queue_restart(then)
        self.player_dies()

    def queue_restart(self, then: str) -> None:
        """The mark written and the restart queued; the Player still runs until Weston stops."""
        self.mark.write_text(UUID(self.display["InvocationID"]).hex + "\n")
        self.display["Job"], self.next_weston = "restart", then

    def weston_crashes(self, then: str | None) -> None:
        """Weston dies by itself (no mark), taking the Player with it; `then` is the Weston PID1
        brings up again, None while none is up."""
        if then is None:
            self.display.update(ActiveState="failed", InvocationID="", Job="")
        else:
            self.weston_up(then)
        self.player_dies()

    def weston_up(self, invocation: str) -> None:
        self.display.update(ActiveState="active", InvocationID=invocation, Job="")

    def player_dies(self) -> None:
        self.player = dict(GONE)
        self.ticks.clear()

    def once(self, effect) -> None:
        """`effect` at the next read of the display unit, and only then."""
        def fire() -> None:
            self.on_display = lambda: None
            effect()
        self.on_display = fire


@pytest.fixture
def booting(tmp_path, monkeypatch):
    """A loop at the boot's cold start over the real driver, on WESTON_1; `pid1` is PID1."""
    loop, _feed, _driver, _running, store = loop_for(tmp_path, monkeypatch)
    command = ColdStart(uuid4(), BOOT, uuid4(), environment("a"))
    mark = tmp_path / "restarted"
    driver = linux.SystemdAppProcessDriver(tmp_path / "roots", store, base_abi="base-v2",
                                           graphics_abi="graphics-v2", plugin_abi="plugins-v2",
                                           proc=tmp_path / "proc", cgroups=tmp_path / "cgroups",
                                           purposeful=mark)
    pid1 = Pid1(driver, mark)
    driver.verify = lambda environment: True                          # the staged root's own tests
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(linux, "systemctl_show", pid1.show)
    # PID1 holds the unit whenever `systemctl show` would not have to load it (issue #136).
    monkeypatch.setattr(linux, "unit_loaded", lambda name: pid1.show(name)["LoadState"] != "not-found")
    monkeypatch.setattr(linux.subprocess, "run", pid1.run)
    monkeypatch.setattr(linux, "read_proc_start_ticks", lambda proc, pid: pid1.ticks.get(pid))
    monkeypatch.setattr(linux, "process_root_matches", lambda *args: True)
    monkeypatch.setattr(linux, "player_device_grants", lambda sysfs: ())
    monkeypatch.setattr(linux, "boottime_ms", lambda: 50_000)       # CLOCK_BOOTTIME is Linux-only
    monkeypatch.setattr(linux, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=lambda seconds: setattr(clock, "now", clock.now + seconds)))
    journal = FileEffectJournal(boot_store(tmp_path / "journal", BOOT))
    loop.broker = AppEffectBroker(boot_id=BOOT, offer_id=command.offer_id,
                                  authorized_environment=command.environment, journal=journal, driver=driver)
    loop.driver, loop.command, loop.proc = driver, command, tmp_path / "proc"
    stages, loop.units = tmp_path / "stages", ((), 0)
    stages.mkdir()
    loop.start = NodeStart(units_every_s=0, directory=stages, units=lambda: loop.units)
    for stage in ("handoff", "storage", "prepare"):
        run_stage(stage, lambda: None, directory=stages)
    yield loop, pid1, store
    loop.probes.close()
    store.close()


def turns(loop, count: int = 10) -> None:
    for _ in range(count):
        loop.turn()
        loop.now += 100


def test_a_cold_start_cut_short_by_displays_restart_starts_again_once_under_the_new_weston(booting):
    """The test Pi's run: the signal range restart lands as the cold start spawns; the Player is
    stopped before the start's look sees it, so the start raises. Nothing has failed: the Player is
    Starting up while Weston restarts, and once the new Weston is up it is started once, under it.
    Mutation probe: let `AppEffectBroker._start_raised` always answer `effect_unknown` -> no second
    spawn, the Player Stopped (could not start)."""
    loop, pid1, store = booting
    pid1.on_spawn = lambda: pid1.restart_on_purpose(then=WESTON_2)
    turns(loop, 1)
    pid1.on_spawn = lambda: None
    assert pid1.spawns == [WESTON_1]
    assert loop.said[-1].state is PlayerWord.STARTING_UP
    turns(loop, 3)                                                   # Weston still restarting
    assert pid1.spawns == [WESTON_1] and loop.said[-1].state is PlayerWord.STARTING_UP
    pid1.weston_up(WESTON_2)
    turns(loop)
    assert pid1.spawns == [WESTON_1, WESTON_2]                       # once, under the new Weston
    assert loop.record.phase == "running" and store.read("launch")["display"] == WESTON_2
    assert PlayerWord.STOPPED not in {stated.state for stated in loop.said}


def test_a_start_after_a_queued_restart_is_recorded_under_the_weston_it_runs_under(booting):
    """The passing runs' order: the restart is queued before the spawn, so the Player's start waits
    it out (After=) and runs under the new Weston, the one its launch must name: the next range
    change then takes it and starts it again once. Mutation probe: record only the Weston read at
    the spawn (`SystemdAppProcessDriver._run_under` answering `at_spawn`) -> the launch names no
    Weston, and the next range change leaves the Player down."""
    loop, pid1, store = booting
    pid1.restart_on_purpose(then=WESTON_2)                           # before the cold start
    turns(loop, 2)
    assert pid1.spawns == [WESTON_2] and store.read("launch")["display"] == WESTON_2
    pid1.restart_on_purpose(then=WESTON_3)                           # the next range change
    turns(loop, 2)
    pid1.weston_up(WESTON_3)
    turns(loop)
    assert pid1.spawns == [WESTON_2, WESTON_3] and loop.record.phase == "running"


def test_a_start_that_fails_under_its_own_weston_stays_down_whatever_display_does_later(booting):
    """The class fix starts nothing else: a Player that dies at once while its Weston lives could
    not start, and a later purposeful restart of that Weston does not start it (issue #125).
    Mutation probe: drop the `taken_by_display` test in `_start_raised` -> a second spawn under
    WESTON_2."""
    loop, pid1, _store = booting
    pid1.on_spawn = pid1.player_dies
    turns(loop, 3)
    pid1.on_spawn = lambda: None
    assert loop.record.phase == "effect_unknown"
    assert (loop.said[-1].state, loop.said[-1].why_stopped) == (PlayerWord.STOPPED, PlayerStopped.COULD_NOT_START)
    pid1.restart_on_purpose(then=WESTON_2)
    turns(loop, 2)
    pid1.weston_up(WESTON_2)
    turns(loop)
    assert pid1.spawns == [WESTON_1]


def test_a_start_for_display_cut_short_by_the_next_restart_belongs_to_that_one(booting):
    """Two range changes back to back: the start the first one makes is cut short by the second,
    which starts it once more; each restart, one start."""
    loop, pid1, _store = booting
    turns(loop, 2)
    pid1.restart_on_purpose(then=WESTON_2)
    turns(loop, 2)
    pid1.on_spawn = lambda: pid1.restart_on_purpose(then=WESTON_3)
    pid1.weston_up(WESTON_2)
    turns(loop, 1)
    pid1.on_spawn = lambda: None
    assert pid1.spawns == [WESTON_1, WESTON_2]
    pid1.weston_up(WESTON_3)
    turns(loop)
    assert pid1.spawns == [WESTON_1, WESTON_2, WESTON_3] and loop.record.phase == "running"


@pytest.mark.parametrize("comes_back", [None, WESTON_2], ids=["weston-down", "new-weston"])
def test_a_cold_start_cut_short_by_westons_own_crash_could_not_start(booting, comes_back):
    """Weston dies by itself as the cold start spawns (no mark: Display restarted nothing), so its
    Player goes with it before the start's look. Nothing starts it again (issue #125), and the
    Player says at once that it could not start, which tells a person to act, never Starting up.
    Mutation probe: judge a start cut short `exited` without `taken_by_display` in
    `AppEffectBroker._start_raised` -> `exited`, Starting up."""
    loop, pid1, _store = booting
    pid1.on_spawn = lambda: pid1.weston_crashes(then=comes_back)
    turns(loop, 1)
    pid1.on_spawn = lambda: None
    assert loop.record.phase == "effect_unknown"
    assert (loop.said[-1].state, loop.said[-1].why_stopped) == (PlayerWord.STOPPED, PlayerStopped.COULD_NOT_START)
    pid1.weston_up(WESTON_3)
    turns(loop)
    assert pid1.spawns == [WESTON_1] and loop.said[-1].state is PlayerWord.STOPPED


def test_a_persons_restart_cut_short_by_displays_restart_starts_once_under_the_new_weston(booting):
    """A person's Restart whose one start a signal range change cuts short belongs to that range
    change: started once under the new Weston, and the restart itself is not repeated.
    Mutation probe: let `_restart_turn` answer `effect_unknown` for a start that raised -> no third
    spawn, the Player Stopped."""
    loop, pid1, _store = booting
    turns(loop, 2)
    loop.broker.restart("asked-once")
    pid1.player_dies()                                               # the stop is done
    pid1.on_spawn = lambda: pid1.restart_on_purpose(then=WESTON_2)
    turns(loop, 1)
    pid1.on_spawn = lambda: None
    assert pid1.spawns == [WESTON_1, WESTON_1]
    assert loop.record.restart.step == "not_started" and loop.said[-1].state is PlayerWord.STARTING_UP
    pid1.weston_up(WESTON_2)
    turns(loop)
    assert pid1.spawns == [WESTON_1, WESTON_1, WESTON_2] and loop.record.phase == "running"
    assert PlayerWord.STOPPED not in {stated.state for stated in loop.said}


def test_a_restart_queued_after_the_starts_first_look_keeps_the_weston_read_at_the_spawn(booting):
    """The restart is queued after the start's first look while the run still lives: the second look
    finds no settled Weston and the same run, so the launch keeps the Weston read at the spawn, the one
    the mark names, and the range change starts the Player once under the new Weston.
    Mutation probe: drop `display is not None` in `SystemdAppProcessDriver._run_under` -> the launch
    names no Weston, and the Player is never started again."""
    loop, pid1, store = booting
    pid1.on_spawn = lambda: (pid1.once(lambda: pid1.queue_restart(then=WESTON_2)),
                             setattr(pid1, "on_spawn", lambda: None))
    turns(loop, 1)
    assert store.read("launch")["display"] == WESTON_1 and loop.record.phase == "running"
    pid1.player_dies()                                               # Weston stops, the Player with it
    turns(loop, 2)
    pid1.weston_up(WESTON_2)
    turns(loop)
    assert pid1.spawns == [WESTON_1, WESTON_2] and loop.record.phase == "running"


def test_a_weston_restarted_between_the_starts_two_looks_is_not_the_runs(booting):
    """Display's restart runs whole between the start's two looks: the run is gone and a new Weston is
    settled, so the run was never under it; the launch keeps the Weston read at the spawn, and the
    Player is started once under the new one.
    Mutation probe: drop `again == observed` in `_run_under` -> the launch names WESTON_2, the mark
    names WESTON_1, and the Player is never started again."""
    loop, pid1, store = booting

    def restarted_whole() -> None:
        pid1.restart_on_purpose(then=WESTON_2)
        pid1.weston_up(WESTON_2)
    pid1.on_spawn = lambda: (pid1.once(restarted_whole), setattr(pid1, "on_spawn", lambda: None))
    turns(loop)
    assert pid1.spawns == [WESTON_1, WESTON_2] and loop.record.phase == "running"
    assert store.read("launch")["display"] == WESTON_2
