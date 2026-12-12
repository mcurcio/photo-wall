"""A browser test that hangs ends its own process, naming itself and where it waits.

Some waits have no bound of their own (a Playwright call the browser never answers, a join), and
pytest has none either, so one stuck test held its leg until the job's limit: every result lost, and
nothing to say which test it was. As pytest-timeout's thread method does, a thread ends the process;
xdist then fails the test by name ("worker 'gw1' crashed while running ...") and starts another
worker for the rest. What it writes first is what the process was doing: Playwright's sync API parks
the test in a greenlet while its event loop runs, so a thread dump alone shows only the loop.
"""

import faulthandler
import gc
import os
import sys
import threading
import traceback
from contextlib import contextmanager

import greenlet

# One test's setup, call and teardown. The slowest takes 17 s on CI's runner.
TEST_SECONDS = 90


@contextmanager
def guarded(name, output, seconds=TEST_SECONDS):
    """End the process when the block takes longer than `seconds`, saying where `name` was to
    `output`, a file pytest does not capture."""
    timer = threading.Timer(seconds, _end, (name, output, seconds))
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def _end(name, output, seconds):
    try:
        print(f"\n{name} did not end within {seconds} s", file=output)
        for parked in [each for each in gc.get_objects() if isinstance(each, greenlet.greenlet)]:
            if parked.gr_frame is not None:
                print(f"\nParked {parked!r}:", file=output)
                traceback.print_stack(parked.gr_frame, file=output)
        output.flush()
        faulthandler.dump_traceback(output, all_threads=True)
    except BaseException:
        traceback.print_exc(file=sys.__stderr__)
    finally:
        os._exit(1)
