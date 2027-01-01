"""tests/browser/hang_guard.py: a test that never ends takes its process down, named, with the stack
it was parked at. Mutation probe: `_end` without the greenlets' stacks -> `waits_for_ever` is not named."""

import os
import subprocess
import sys
from pathlib import Path

HUNG = """
import sys, threading
import greenlet
from hang_guard import guarded

def waits_for_ever(loop):
    loop.switch()

test = greenlet.getcurrent()        # as Playwright's sync API: the test is parked, its loop runs
with guarded("tests/browser/test_x.py::test_hangs", sys.stderr, seconds=0.2):
    waits_for_ever(greenlet.greenlet(lambda: threading.Event().wait()))
"""


def test_a_hung_test_ends_its_process_and_says_where_it_waits():
    ended = subprocess.run([sys.executable, "-c", HUNG], cwd=Path(__file__).parent / "browser",
                           capture_output=True, text=True, timeout=30, check=False)
    assert ended.returncode == 1
    assert "tests/browser/test_x.py::test_hangs did not end within 0.2 s" in ended.stderr
    assert "in waits_for_ever" in ended.stderr


def test_a_hung_test_says_what_playwright_last_did(tmp_path):
    """Mutation probe: `_end` without the log -> the last step is not in the output."""
    log = tmp_path / "log"
    log.write_text("".join(f"pw:api step {number}\n" for number in range(200)))
    ended = subprocess.run([sys.executable, "-c", HUNG], cwd=Path(__file__).parent / "browser",
                           env={**os.environ, "DEBUG_FILE": str(log)},
                           capture_output=True, text=True, timeout=30, check=False)
    assert "pw:api step 199\n" in ended.stderr
    assert "pw:api step 100\n" not in ended.stderr     # its end, not all of it


def test_a_test_that_ends_in_time_is_left_alone():
    ended = subprocess.run([sys.executable, "-c", "import sys, time\nfrom hang_guard import guarded\n"
                            "with guarded('x', sys.stderr, seconds=0.2):\n    pass\ntime.sleep(0.5)"],
                           cwd=Path(__file__).parent / "browser", capture_output=True, text=True, timeout=30, check=False)
    assert (ended.returncode, ended.stderr) == (0, "")


def test_a_process_stuck_where_no_python_thread_can_run_is_ended_too():
    """`PyDLL` keeps the interpreter's lock through the call. Mutation probe: leave out faulthandler's
    own timer -> the process sleeps on and ends well."""
    ended = subprocess.run([sys.executable, "-c", "import ctypes, sys, hang_guard\nhang_guard.SILENT_SECONDS = 0.1\n"
                            "with hang_guard.guarded('x', sys.stderr, seconds=0.1):\n    ctypes.PyDLL(None).sleep(3)"],
                           cwd=Path(__file__).parent / "browser", capture_output=True, text=True, timeout=30, check=False)
    assert ended.returncode == 1
    assert "Timeout (" in ended.stderr
