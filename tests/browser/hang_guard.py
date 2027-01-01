"""A browser test that hangs ends its own process, naming itself and where it waits.

Some waits have no bound of their own (a Playwright call the browser never answers, a join), and
pytest has none either, so one stuck test held its leg until the job's limit: every result lost, and
nothing to say which test it was. As pytest-timeout's thread method does, a thread ends the process;
xdist then fails the test by name ("worker 'gw1' crashed while running ...") and starts another
worker for the rest. What it writes first is what the process was doing: Playwright's sync API parks
the test in a greenlet while its event loop runs, so a thread dump alone shows only the loop. Then
what Playwright last did in the browser (`logged`), the only account of a call it never finished.
"""

import faulthandler
import gc
import os
import sys
import tempfile
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path

import greenlet

# One test's setup, call and teardown. The slowest takes 18 s on CI's runner.
TEST_SECONDS = 60
# How much longer a process that cannot say so itself is given: one stuck in C code that never lets
# another Python thread run, which only faulthandler's own thread can still end.
SILENT_SECONDS = 15
# How much of the end of Playwright's log a hang prints: the hung call's steps and some before it.
LOG_LINES = 80


@contextmanager
def logged():
    """Playwright's driver, started inside, writes its calls' steps and the browser's own output to a
    file of this process, for `_end`. A `DEBUG` or `DEBUG_FILE` already set is the developer's own."""
    if "DEBUG" in os.environ or "DEBUG_FILE" in os.environ:
        yield
        return
    with tempfile.TemporaryDirectory(prefix="playwright-log-") as folder:
        os.environ.update(DEBUG="pw:api,pw:browser", DEBUG_FILE=str(Path(folder) / "log"))
        try:
            yield
        finally:
            del os.environ["DEBUG"], os.environ["DEBUG_FILE"]


@contextmanager
def guarded(name, output, seconds=TEST_SECONDS):
    """End the process when the block takes longer than `seconds`, saying where `name` was to
    `output`, a file pytest does not capture."""
    timer = threading.Timer(seconds, _end, (name, output, seconds))
    timer.daemon = True
    faulthandler.dump_traceback_later(seconds + SILENT_SECONDS, exit=True, file=output)
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
        faulthandler.cancel_dump_traceback_later()


def _end(name, output, seconds):
    try:
        print(f"\n{name} did not end within {seconds} s", file=output)
        for parked in [each for each in gc.get_objects() if isinstance(each, greenlet.greenlet)]:
            if parked.gr_frame is not None:
                print(f"\nParked {parked!r}:", file=output)
                traceback.print_stack(parked.gr_frame, file=output)
        log = Path(os.environ.get("DEBUG_FILE", ""))
        if log.is_file():
            print("\nPlaywright's last steps:", file=output)
            print(*log.read_text(errors="replace").splitlines()[-LOG_LINES:], sep="\n", file=output)
        output.flush()
        faulthandler.dump_traceback(output, all_threads=True)
    except BaseException:
        traceback.print_exc(file=sys.__stderr__)
    finally:
        os._exit(1)
