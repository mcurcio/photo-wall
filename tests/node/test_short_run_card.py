"""A Player that exits before the broker's first turn still gets its card (issues #123, #125).

Seen in CI's PID1 `failure` leg (2026-11-19): the cold start spawned the Player, which exited at
once; the broker's first turn found nothing current, so its run facts were never written, the
health judge never raised `app_absent`, and the Frame stayed dark with no card. The rule
(`appliance.kernel.app_facts`): a run has started once the launch names it, and a started run a
known turn finds not current has exited, since that turn. The broker keeps that run state and
every feed page carries it whole, so neither a reader's feed gap nor a judge or broker that starts
again loses it, nor the exit's time (issue #137).

The real BrokerLoop turn runs the real AppEffectBroker (its real cold start) over the real
SystemdAppProcessDriver (its real `start`); only its edges are scripted: `systemctl show` rows,
/proc and the spawn. The facts it writes go through the real HealthJudge to the card.
"""
from __future__ import annotations

import itertools
import subprocess
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from node.apps.test_app_unit_settling import Unit
from node.test_node_linux_adapters import store as boot_store
from node.test_node_probe_broker import FAST, loop_for
from test_node_boot import environment

from appliance.apps import process_linux as linux
from appliance.apps.broker import AppEffectBroker, ColdStart, RunningApp
from appliance.apps.broker_runner import BrokerLoop, answer_broker_feed
from appliance.apps.lifecycle_storage import FileEffectJournal
from appliance.apps.probe import SHIPPED_TIMING, UNSEEN_INVOCATION, AppRunKey
from appliance.apps.probe_channel import ProbeThread
from appliance.display_host.overlay.instruction import PULSE_DEADLINE_MS
from appliance.feed import Feed
from appliance.health.judge import APP_ABSENT, HealthJudge
from appliance.health.runner import BrokerFeedReader
from appliance.kernel.app_facts import APP_RUN_STATE
from contracts.node_faults import FAULTS
from contracts.node_protocol import NodeProcessIdentity

RAISE = FAULTS[APP_ABSENT].raise_window_ms
OUTPUT = "Virtual-1"


class Wall:
    """The broker's turn and the judge reading its feed, on one clock (`loop.now`)."""

    def __init__(self, loop, feed) -> None:
        self.loop, self.feed, self.taken = loop, feed, []
        self.probes = [loop.probes]  # every loop's probe thread, closed by the fixture
        self.restart_judge()

    def restart_judge(self) -> None:
        """A new health judge process: a new judge and a new reader, knowing nothing."""
        self.reader = BrokerFeedReader("broker", Path("/nonexistent/feed.sock"))
        self.reader._read = self._read
        self.judge = HealthJudge(period_ms=SHIPPED_TIMING.period_ms, miss_limit=SHIPPED_TIMING.miss_limit,
                                 startup_ms=SHIPPED_TIMING.startup_ms,
                                 pulse_deadline_ms=PULSE_DEADLINE_MS, catalogue=FAULTS)
        # Display's snapshot: the Output on, nothing admitted (no Player ever held it).
        self.judge.observe_outputs([{"output_id": OUTPUT, "connected": True, "admitted": None,
                                     "offered": None, "holding": False, "not_handed_off": None,
                                     "power": "on"}], self.loop.now)

    def restart_broker(self) -> None:
        """A new broker process within the boot: a new feed (a new incarnation, an empty ring) and
        a new loop built as `broker_runner.main` builds it (its own run state, `facts`, left to
        the loop), over the same boot store, journal and driver: what a broker keeps across its
        restarts lives there."""
        old = self.loop
        self.feed = Feed(512)
        probes = ProbeThread(self.feed, clock=lambda: loop.now, timing=FAST)
        probes.check = lambda: None
        self.probes.append(probes)
        loop = BrokerLoop(broker=old.broker, store=old.store, driver=old.driver, listener=old.listener,
                          probes=probes, feeds=old.feeds, display=old.display, clock=lambda: loop.now)
        loop.now = old.now
        self.loop = loop

    def turn(self, *, gap: bool = False) -> dict | None:
        """One broker turn, then the judge reads the feed until caught up, through the health
        runner's reader and the broker's own answer (`gap`: before the read, more newer facts
        than the ring holds, so the read has a gap). The run state the last page handed over."""
        self.loop.turn()
        for _ in range(513 if gap else 0):
            self.feed.append("unrelated", {})
        self.reader.drain(self.judge, lambda: self.loop.now)
        while self.reader.cursor.after < self.feed.read(0, incarnation=None, limit=1).latest:
            self.reader.drain(self.judge, lambda: self.loop.now)
        return self.taken

    def _read(self, request: dict) -> dict:
        page = answer_broker_feed(self.feed, self.loop.facts, request)
        self.taken = page[APP_RUN_STATE]
        return {"accepted": True, **page}

    def card(self, now: int) -> tuple[str, str]:
        (instruction,) = self.judge.instructions(now, wall_ms=now)
        assert instruction.tint, instruction
        return instruction.lines


@pytest.fixture
def cold_start(tmp_path, monkeypatch):
    """`cold_start(spawned)`: the broker's real cold start, whose spawn runs `spawned(unit)`;
    returns the Wall and the record. The unit is then gone (the Player exited and `--collect`
    unloaded it) before the broker's first turn."""
    loop, feed, _driver, _running, store = loop_for(tmp_path, monkeypatch)
    driver = linux.SystemdAppProcessDriver(tmp_path / "roots", store, base_abi="base-v2",
                                           graphics_abi="graphics-v2", plugin_abi="plugins-v2",
                                           proc=tmp_path / "proc", cgroups=tmp_path / "cgroups",
                                           sysfs=tmp_path / "sys", purposeful=tmp_path / "restarted")
    driver.verify = lambda environment: True  # the root image's mount is not this test's
    placeholder = RunningApp(environment("a"), NodeProcessIdentity(1, 1, uuid4()), 1, uuid4())
    unit = Unit(driver, placeholder)
    unit.state("inactive", pid="0", load="not-found")
    monkeypatch.setattr(linux, "systemctl_show", unit.show)
    monkeypatch.setattr(linux, "read_proc_start_ticks", lambda proc, pid: unit.ticks.get(pid))
    monkeypatch.setattr(linux, "process_root_matches", lambda *args: True)
    monkeypatch.setattr(linux, "boottime_ms", lambda: 50_000)  # CLOCK_BOOTTIME is Linux-only
    monkeypatch.setattr(linux, "time", SimpleNamespace(monotonic=itertools.count().__next__,
                                                       sleep=lambda seconds: None))
    command = ColdStart(uuid4(), uuid4(), uuid4(), environment("a"))
    journal = FileEffectJournal(boot_store(tmp_path / "journal", command.kernel_boot_id))
    loop.broker = AppEffectBroker(boot_id=command.kernel_boot_id, offer_id=command.offer_id,
                                  authorized_environment=command.environment, journal=journal,
                                  driver=driver)
    loop.driver = driver

    def start(spawned):
        def run(command_line, *args, **kwargs):
            if command_line[0] == "/usr/bin/systemd-run":
                spawned(unit, command)
            return subprocess.CompletedProcess(command_line, 0, "\n", "")  # `systemctl show --property=Job`
        monkeypatch.setattr(linux.subprocess, "run", run)
        record = loop.broker.cold_start(command)
        unit.state("inactive", pid="0", load="not-found")  # exited; --collect unloaded it
        walls.append(Wall(loop, feed))
        return walls[-1], record

    walls: list[Wall] = []
    yield start
    for probes in [probes for wall in walls for probes in wall.probes] or [loop.probes]:
        probes.close()
    store.close()


def seen(unit, command):
    """The spawn the driver's first look sees running (CI's case: pid 324)."""
    unit.active(RunningApp(command.environment, NodeProcessIdentity(324, 11195, uuid4()), 1,
                           command.operation_id))


def unseen(unit, command):
    """A spawn whose process exits before the driver's first look."""


def test_a_player_that_exits_before_the_first_turn_gets_its_card(cold_start):
    """Mutation probe: judge the state from the turn's current run alone (`_launch_run` returns
    `run`) -> no run state and the card is never shown."""
    wall, record = cold_start(seen)
    assert record.phase == "running"
    run = AppRunKey.of(record.running).document()
    assert wall.turn() == {"run": run, "exited_ms": 0}
    wall.loop.now += RAISE
    assert wall.turn() == {"run": run, "exited_ms": 0}  # the same state, its time unchanged
    assert wall.card(wall.loop.now)[1] == f"{APP_ABSENT} · Output {OUTPUT}"
    assert wall.loop.broker.journal.current().phase == "down"  # nothing starts it again (#125)


def test_a_player_no_look_saw_still_gets_its_card(cold_start):
    """The spawn's process exited before the driver's first look: the launch's epoch alone names
    the run. Mutation probe: `AppRunKey.of_launch` answers only a seen run (None otherwise) -> no
    run state, no card."""
    wall, record = cold_start(unseen)
    assert record.phase == "effect_unknown"
    run = AppRunKey(UNSEEN_INVOCATION, 0, 0, 1).document()
    assert wall.turn() == {"run": run, "exited_ms": 0}
    wall.loop.now += RAISE
    wall.turn()
    assert wall.card(wall.loop.now)[1] == f"{APP_ABSENT} · Output {OUTPUT}"


def test_a_feed_gap_before_the_window_loses_no_exit(cold_start):
    """The judge's read had a gap (the ring lost what it missed): the page's run state is whole,
    so the exit opens `app_absent` and the card shows. Mutation probe: the reader ignores the
    page's run state -> no card."""
    wall, record = cold_start(seen)
    run = AppRunKey.of(record.running).document()
    assert wall.turn(gap=True) == {"run": run, "exited_ms": 0}
    assert wall.reader.gaps == 1
    wall.loop.now += RAISE
    wall.turn()
    assert wall.card(wall.loop.now)[1] == f"{APP_ABSENT} · Output {OUTPUT}"



def test_a_run_first_seen_after_its_start_gave_up_keeps_its_name_when_it_exits(cold_start):
    """No look in `start`'s 5 s saw the spawn (its launch record names no run), a later turn sees
    it, and then it exits: one run, named once. Before the rule, the exit turn read the launch
    record's unseen name, which differs from the seen one, and took it for a second run: a false
    start, which withdraws a pending `app_absent`. Mutation probe: drop RunFacts' same-launch rule
    -> the exit turn's state names the unseen run."""
    spawned = {}
    wall, record = cold_start(lambda unit, command: spawned.update(unit=unit, command=command))
    assert record.phase == "effect_unknown"
    unit, command = spawned["unit"], spawned["command"]
    late = RunningApp(command.environment, NodeProcessIdentity(324, 11195, uuid4()), 1, command.operation_id)
    unit.active(late)                                   # the spawn shows itself after `start` gave up
    run = AppRunKey.of(late).document()
    assert wall.turn() == {"run": run, "exited_ms": None}
    unit.state("inactive", pid="0", load="not-found")   # then it exits
    wall.loop.now += 1_000
    assert wall.turn() == {"run": run, "exited_ms": 1_000}
    wall.loop.now += RAISE
    wall.turn()
    assert wall.card(wall.loop.now)[1] == f"{APP_ABSENT} · Output {OUTPUT}"


def test_a_dead_players_card_survives_a_judge_or_broker_restart_with_its_first_time(cold_start):
    """Issue #137: the Player died at 01:00. A new health judge (it knows nothing) and, separately,
    a new broker (a new feed, an empty ring) each still bring the card back at once, and its time
    is the first death's, 01:00, never the restart's: the broker keeps the run state and hands it
    whole to every read. Mutation probe: the broker's page leaves out the run state (or its exit
    time) -> no card after the restart, or one "since" the restart."""
    wall, _record = cold_start(seen)
    died = 3_600_000                                    # 01:00 on the boot clock the card reads as wall
    wall.loop.now = died
    wall.turn()                                         # the turn that finds the run gone
    wall.loop.now += RAISE
    wall.turn()
    expected = ("Photos paused — the player stopped · since 01:00", f"{APP_ABSENT} · Output {OUTPUT}")
    assert wall.card(wall.loop.now) == expected

    wall.loop.now += 10 * 60_000                        # 01:10: the judge starts again
    wall.restart_judge()
    wall.turn()
    assert wall.card(wall.loop.now) == expected

    wall.loop.now += 10 * 60_000                        # 01:20: the broker starts again
    wall.restart_broker()
    wall.turn()
    assert wall.card(wall.loop.now) == expected

    wall.loop.now += 10 * 60_000                        # 01:30: then the judge, which reads only the new broker
    wall.restart_judge()
    wall.turn()
    assert wall.card(wall.loop.now) == expected
    assert wall.loop.broker.journal.current().phase == "down"  # nothing started it again (#125)
