"""The display controller stops at once on systemd's SIGTERM (appliance/display_host/runner.py `_stopping`),
and its unit's stop step still states every port and Display Can't tell.

The bench (PR 165): on a signal range change the controller took about 10.7 s to stop, and Weston's restart
waited behind it with the screen blank. Its stop joined each worker in turn, each up to 5 s, and a worker
in a DDC/CI, CEC or shell call held it the whole time. Here the real `main` runs in its own process, its
composition replaced by workers each busy in a 10 s call whose `stop` joins as the real ones do; SIGTERM
must end the process within a second, the CEC addresses given back once.

Mutation probes: restore the serial joins in `_stopping.__exit__` (`self._power.stop()` and the rest, each
joining up to 5 s) -> the first test fails; delete `ExecStopPost` from the unit -> the second fails.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest
from support.repo import REPO

from appliance.display_host import runner

UNIT = REPO / "appliance/systemd/photo-wall-display-controller.service"
EXIT_SECONDS = 1.0
READY_SECONDS = 30.0

# The real `main`, in its own process: every collaborator it composes is replaced, each worker busy in a
# 10 s call (as one in a DDC/CI read is) whose `stop(timeout)` joins it as the real workers' do.
_MAIN = r'''
import contextlib, socket as real, sys, threading, time, types
from pathlib import Path
from appliance.display_host import runner

runtime, cleared = Path(sys.argv[1]), Path(sys.argv[2])

class Busy:
    def __init__(self, *args, **kwargs):
        self._thread = threading.Thread(target=time.sleep, args=(10,), daemon=True)
    def start(self):
        self._thread.start()
    def stop(self, timeout=5.0):
        self._thread.join(timeout)
    def shell_output(self, output_id):
        pass

class Cards(Busy):
    def power_sink(self, sink):
        return sink
    def picture_shell(self, shell):
        return shell

class Cec:
    def close(self, timeout=2.0):
        with cleared.open("a") as out:
            out.write(f"{timeout}\n")

class Backend:
    def __init__(self, channel, **kwargs):
        # A presented frame is checked by the held process, never by a program (decision 0046).
        # Both questions go to one GrantedProcess: a process only the other verified is never held.
        verify, alive = kwargs["verify_process"], kwargs["process_alive"]
        assert (verify.__qualname__, alive.__qualname__) == ("GrantedProcess.verify", "GrantedProcess.alive")
        assert verify.__self__ is alive.__self__
        self.output_listeners = []
        self.current_mode = lambda output_id: None

def power_controller(*args, **kwargs):
    power = Busy()
    power.switched = lambda said: None
    return power, Cec()

@contextlib.contextmanager
def feed_listener(controller):
    listener, other = real.socketpair()
    with listener, other:
        yield types.SimpleNamespace(listener=listener, serve=lambda: None)

ready = []
def settle(*args):
    if not ready:
        ready.append(True)
        print("ready", flush=True)

nothing = lambda *args, **kwargs: types.SimpleNamespace(trials=None)
session = types.SimpleNamespace(start=lambda: None, state=types.SimpleNamespace(put=lambda key, value: None), desired=types.SimpleNamespace(
    on_change=lambda callback: None, get=lambda key: None))
for name, value in {
    "_unit": lambda unit: {"MainPID": "1"}, "display_session": lambda digest, **methods: session,
    "WestonBackend": Backend, "DdcChannel": nothing, "CentralCardWiring": Cards,
    "FilePortMemory": lambda path: types.SimpleNamespace(load=lambda: types.SimpleNamespace(drops_signal=frozenset())),
    "BusReportSink": nothing, "BusPictureSink": nothing, "BusTrialSink": nothing, "BusLayerSink": nothing,
    "power_controller": power_controller, "picture_controller": lambda *args, **kwargs: Busy(),
    "ScreenTurns": Busy, "ShellRegions": Busy, "Trials": nothing, "Handoffs": nothing,
    "document_feed": lambda *args: (lambda key, document: None), "Controller": nothing,
    "OutputReporter": nothing, "PowerObservations": nothing, "LayerStatements": nothing, "KernelPorts": nothing,
    "feed_listener": feed_listener, "settle": settle,
}.items():
    setattr(runner, name, value)
# The shell's sockets are Linux's SOCK_SEQPACKET with SO_PASSCRED; elsewhere a stream socket stands in.
runner.socket = types.SimpleNamespace(
    socket=real.socket, AF_UNIX=real.AF_UNIX, SOL_SOCKET=real.SOL_SOCKET,
    SOCK_SEQPACKET=getattr(real, "SOCK_SEQPACKET", real.SOCK_STREAM) if sys.platform == "linux" else real.SOCK_STREAM,
    SO_PASSCRED=getattr(real, "SO_PASSCRED", real.SO_REUSEADDR))
compositor = real.socket(real.AF_UNIX, runner.socket.SOCK_SEQPACKET)
compositor.bind(str(runtime / "control.sock"))
compositor.listen(1)
sys.argv = ["display-controller", "--runtime", str(runtime)]
runner.main()
'''


def test_sigterm_exits_within_a_second(tmp_path):
    runtime = tmp_path / "run"
    runtime.mkdir()
    cleared = tmp_path / "cleared"
    process = subprocess.Popen([sys.executable, "-c", _MAIN, str(runtime), str(cleared)], cwd=REPO,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env={**os.environ, "PYTHONPATH": str(REPO)})
    try:
        began = time.monotonic()
        line = process.stdout.readline()
        assert line.strip() == "ready", process.stderr.read() if process.poll() is not None else line
        assert time.monotonic() - began < READY_SECONDS
        time.sleep(.2)                                # every worker is in its call
        process.send_signal(signal.SIGTERM)
        sent = time.monotonic()
        try:
            code = process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pytest.fail("the controller did not exit within 15 s of SIGTERM")
        took = time.monotonic() - sent
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
        stderr = process.stderr.read()
        process.stderr.close()
    assert code == 0, stderr
    assert took < EXIT_SECONDS, f"exited {took:.2f} s after SIGTERM"
    assert cleared.read_text().splitlines() == [str(runner.CEC_CLEAR_SECONDS)]   # given back once, bounded


def test_last_word_states_cant_tell_after_stop(monkeypatch):
    """However fast it stops, the unit's stop step still runs the launcher with the last word alone, and
    systemd's stop timeout is the default, not raised to hide a slow stop; no restart is added for it
    (issue #125)."""
    unit = UNIT.read_text().splitlines()
    (stop,) = [line for line in unit if line.startswith("ExecStopPost=")]
    assert stop.startswith("ExecStopPost=-") and stop.endswith("display-controller --last-word")
    assert not [line for line in unit if line.startswith("TimeoutStopSec=")]
    assert [line for line in unit if line.startswith("Restart")] == ["Restart=always", "RestartSec=2"]
    written = []
    monkeypatch.setattr(runner, "write_last_word", lambda: written.append("cant_tell"))
    monkeypatch.setattr(sys, "argv", ["display-controller", "--last-word"])
    runner.main()
    assert written == ["cant_tell"]

