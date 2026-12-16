"""Issue #136: a Player that stays down no longer floods the Pi's journal.

Since #125 nothing restarts a dead Player, and PID1 unloads its transient unit (`systemd-run
--collect`). The broker still looks at the unit every turn (ten a second), and `systemctl show` of
a name PID1 does not hold asks PID1 to load it, which logs "Failed to open
/run/systemd/transient/photo-wall-node-player.service" each time: about 730 lines a minute on the
test Pi (render bench on PR #135, 2026-10-23), on a RAM root, until a person reboots.

The real SystemdAppProcessDriver runs; only `subprocess.run` is scripted, as PID1 would answer.
"""
from __future__ import annotations

import subprocess
from uuid import uuid4

from node.test_node_linux_adapters import store as boot_store
from test_node_boot import environment

from appliance.apps import process_linux as linux
from appliance.apps.lifecycle_storage import primitive


class Pid1:
    """`systemctl show` and `systemctl list-units` of the Player's unit, as PID1 answers them."""

    def __init__(self) -> None:
        self.held = False          # whether PID1 holds the unit now
        self.calls: list[str] = []

    def run(self, args, **kwargs):
        verb = args[1]
        self.calls.append(verb)
        if verb == "list-units":
            line = f"{linux.UNIT} loaded active running Photo Wall Player\n" if self.held else ""
            return subprocess.CompletedProcess(args, 0, line, "")
        assert verb == "show" and args[2] == linux.UNIT, args
        # A name PID1 does not hold is loaded to answer, and the load of a collected transient
        # unit fails: this is the call that logs.
        rows = (dict(LoadState="loaded", ActiveState="inactive", SubState="dead") if self.held
                else dict(LoadState="not-found", ActiveState="inactive", SubState="dead"))
        rows.update(MainPID="0", InvocationID="", ControlGroup="", RootDirectory="")
        return subprocess.CompletedProcess(args, 0, "".join(f"{k}={v}\n" for k, v in rows.items()), "")


def driver_with_launch(tmp_path, monkeypatch, *, launched: bool = True):
    pid1 = Pid1()
    monkeypatch.setattr(linux.subprocess, "run", pid1.run)
    store = boot_store(tmp_path / "store", uuid4())
    if launched:
        store.write("launch", {"environment": primitive(environment("a")), "operation_id": str(uuid4()),
                               "epoch": 1, "running": None, "display": None, "started_ms": 0})
    driver = linux.SystemdAppProcessDriver(tmp_path / "roots", store, base_abi="base-v2",
                                           graphics_abi="graphics-v2", plugin_abi="plugins-v2",
                                           proc=tmp_path / "proc", cgroups=tmp_path / "cgroups")
    return driver, pid1


def test_a_collected_player_is_shown_once_then_only_listed(tmp_path, monkeypatch):
    driver, pid1 = driver_with_launch(tmp_path, monkeypatch)
    for _ in range(50):                      # five seconds of broker turns
        assert driver.current() is None
    assert pid1.calls.count("show") == 1, pid1.calls
    assert pid1.calls.count("list-units") == 49, pid1.calls


def test_no_launch_is_quiet_as_well(tmp_path, monkeypatch):
    driver, pid1 = driver_with_launch(tmp_path, monkeypatch, launched=False)
    for _ in range(10):
        assert driver.current() is None
    assert pid1.calls.count("show") == 1, pid1.calls


def test_the_unit_held_again_is_shown_again(tmp_path, monkeypatch):
    """A person's restart (or any start) makes PID1 hold the unit again: the next look shows it,
    and a later collection is noticed by that show."""
    driver, pid1 = driver_with_launch(tmp_path, monkeypatch)
    driver.current()
    driver.current()
    pid1.held = True
    driver.current()
    driver.current()
    assert pid1.calls == ["show", "list-units", "list-units", "show", "show"], pid1.calls
    pid1.held = False
    driver.current()                         # the show that finds it gone
    driver.current()
    assert pid1.calls[5:] == ["show", "list-units"], pid1.calls


def test_the_answer_without_a_show_is_the_one_show_gives(tmp_path, monkeypatch):
    driver, pid1 = driver_with_launch(tmp_path, monkeypatch)
    shown = driver._look()
    assert driver._look() == shown == {"LoadState": "not-found", "ActiveState": "inactive",
                                       "SubState": "dead", "MainPID": "0", "InvocationID": "",
                                       "ControlGroup": "", "RootDirectory": ""}
    assert pid1.calls == ["show", "list-units"], pid1.calls



def test_unit_loaded_finds_the_unit_on_its_line(monkeypatch):
    pid1 = Pid1()
    monkeypatch.setattr(linux.subprocess, "run", pid1.run)
    assert not linux.unit_loaded(linux.UNIT)
    pid1.held = True
    assert linux.unit_loaded(linux.UNIT)
