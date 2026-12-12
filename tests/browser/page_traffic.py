"""What a browser test's pages ask of a test server, ended before that server stops.

The console polls, so a test's block often ends with a request on its way. A request a test routed
runs Python (`page.route`'s handler), and its `route.fetch()` against a server that is stopping
fails: "read ECONNRESET" or "connect ECONNREFUSED", which Playwright raises from whatever call comes
next (`Tracing.stop` at teardown, or the next test's `Tracing.start`: one connection serves them
all). So a server asks here first, `stop_requests_to(origin)`, while it still answers:

- from then on each request a page sends to that origin is refused in the browser, as a stopped
  server would, and reaches no route handler of the test;
- the route handlers already running end, answered by the server;
- a test may still `unroute` or `unroute_all`: the refusals stay, so the page's interception never
  goes off. Playwright lets every request go on when it turns a page's interception off, and
  refusing one of those afterwards fails: "Route is already handled!".
- each stream a page holds open to that origin (an `EventSource`: Home's changes stream, decision
  0039, which the console opens on sign-in) is closed by the page, as a page left behind would. The
  server waits for every response still being sent before it stops, and a stream never ends by
  itself: left open, it held each stop for the server's whole grace (operator_harness.GRACE_SECONDS).

The `context` each test gets is watched by tests/browser/conftest.py and every server of the harness
stops this way (`operator_harness.operator_server`), so no test does anything about it.
"""

import functools
import time
from contextlib import contextmanager

from playwright.sync_api import Error as PlaywrightError

# How long a running route handler may take to end once its server is asked to stop. The server
# still answers it, so only a handler that waits for something else ever takes this long.
HANDLER_SECONDS = 10

# Before any script of a page's document: each EventSource it opens is kept, so it can be closed.
_KEEP_STREAMS = """(() => {
    if (!window.EventSource || window.__testStreams) return;
    const streams = window.__testStreams = new Set();
    window.EventSource = class extends window.EventSource {
        constructor(...args) { super(...args); streams.add(this); }
        close() { streams.delete(this); super.close(); }
    };
})()"""
# The page closes each stream it holds to `origin`.
_CLOSE_STREAMS = """(origin) => {
    for (const stream of window.__testStreams || []) {
        if (stream.url.startsWith(origin + "/")) stream.close();
    }
}"""

_watched = []


def stop_requests_to(origin):
    """No page asks `origin` anything more, and no route handler is still running."""
    for traffic in _watched:
        traffic.stop_requests_to(origin)


@contextmanager
def watched(context):
    """Follow the route handlers of `context` and of every page it opens."""
    traffic = _Traffic(context)
    _watched.append(traffic)
    try:
        yield
    finally:
        _watched.remove(traffic)


class _Traffic:
    def __init__(self, context):
        self._context = context
        self._stopped = set()   # the origins whose servers have stopped, or are about to
        self._running = []      # the URL each running route handler is answering
        self._followed = {}     # a test's handler -> the one Playwright calls in its place
        context.add_init_script(_KEEP_STREAMS)
        for target in (context, *context.pages):
            self._follow(target)
        context.on("page", self._follow)

    def _follow(self, target):
        """Every handler `target.route` registers from now on is followed (`unroute` finds it by
        the test's own handler), and ends without ending the refusals."""
        route, unroute, unroute_all = target.route, target.unroute, target.unroute_all
        registered = []     # (url, the test's handler)

        def follow_route(url, handler, **options):
            registered.append((url, handler))
            return route(url, self._handler(handler), **options)

        def keep_refusing():
            """On `target` itself, before its last handler goes: each has its own interception."""
            for origin in self._stopped:
                route(origin + "/**", _refuse)

        def end_route(url, handler=None):
            keep_refusing()
            unroute(url, handler and self._handler(handler))

        def end_every_route(**options):
            if self._stopped:
                # One by one, since Playwright's own `unroute_all` takes the refusals too. `options`
                # say what becomes of running handlers: with interception on, they end as usual.
                keep_refusing()
                for url, handler in registered:
                    unroute(url, self._handler(handler))
            else:
                unroute_all(**options)
            registered.clear()

        target.route, target.unroute, target.unroute_all = follow_route, end_route, end_every_route

    def _handler(self, handler):
        if handler not in self._followed:
            # `updated=()`: Playwright keeps its own wrapper in a handler's __dict__.
            @functools.wraps(handler, updated=())
            def follow(route, *request):
                url = route.request.url
                if any(url.startswith(origin + "/") for origin in self._stopped):
                    _refuse(route)
                    return
                self._running.append(url)
                try:
                    handler(route, *request)
                finally:
                    self._running.remove(url)

            self._followed[handler] = follow
        return self._followed[handler]

    def stop_requests_to(self, origin):
        self._stopped.add(origin)
        if self._context.is_closed():
            return
        self._context.route(origin + "/**", _refuse)
        for page in self._context.pages:
            try:
                page.evaluate(_CLOSE_STREAMS, origin)
            except PlaywrightError:
                pass    # closed, or between documents: the document that held a stream is gone with it
        deadline = time.monotonic() + HANDLER_SECONDS
        while self._running:
            assert time.monotonic() < deadline, f"route handlers did not end: {self._running}"
            self._context.cookies()     # any exchange with the browser lets the handlers run on


def _refuse(route):
    route.abort("connectionrefused")
