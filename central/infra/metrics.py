"""Central's metrics for Prometheus (decision 0052), on a port of their own, off unless METRICS_PORT_ENV names
one. The port asks nobody who they are and answers Frames' and Nodes' names, so it is for a monitoring network,
never the console's port.

A scrape takes one look and keeps nothing: the same fleet look Hardware and the watch of problems judge by,
each Frame's kept word, the open problems and the places told of them. So a number here never disagrees with a
page, and nothing is judged a second time. A look that fails says `photo_wall_look_ok 0` and leaves its numbers
out, rather than repeating old ones."""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from contextvars import copy_context
from typing import Any, Final

from prometheus_client import (
    CollectorRegistry,
    PlatformCollector,
    ProcessCollector,
    start_http_server,
)
from prometheus_client.core import GaugeMetricFamily, Metric

from central.db import Database, DatabaseTransactionClock
from central.fleet.fleet_look import FleetLook, fleet_look_in
from central.infra.node_link_latest import latest_values_in, stated_values
from central.scheduler import SchedulerFacts, SchedulerStatus
from contracts.layers import PlayerWord
from contracts.node_observation import HostMetricsState, decode_host_metrics_state
from contracts.node_state import HOST_LINE, HOST_METRICS_KEY

log = logging.getLogger(__name__)

METRICS_PORT_ENV: Final = "PHOTO_WALL_METRICS_PORT"
_CLOCK: Final = DatabaseTransactionClock()
_WELL: Final = frozenset({SchedulerStatus.OK, SchedulerStatus.DEGRADED, SchedulerStatus.DISABLED})


def metrics_port(value: str | None) -> int | None:
    """The port METRICS_PORT_ENV names; None: metrics are off. ValueError for anything that is no port."""
    if not value:
        return None
    if not value.isascii() or not value.isdigit() or not 0 < int(value) < 65536:
        raise ValueError(f"{METRICS_PORT_ENV} is not a port")
    return int(value)


def _gauge(name: str, says: str, labels: Iterable[str], samples: Iterable[tuple[tuple[str, ...], float]]) -> Metric:
    family = GaugeMetricFamily(f"photo_wall_{name}", says, labels=tuple(labels))
    for values, number in samples:
        family.add_metric(values, number)
    return family


class CentralCollector:
    """One scrape's metrics. `scheduler`: how Central's scheduler stands now; `watching`: the watch of
    problems' own health (`ProblemWatch.health`), as /healthz says it. A scrape is answered on a thread
    nobody here starts, so what this context reads Nodes from (central/infra/node_link_latest.py `read_from`)
    is taken when the collector is made."""

    def __init__(self, db: Database, scheduler: Callable[[], SchedulerFacts], watching: Callable[[], dict[str, Any]],
                 version: str) -> None:
        self._db, self._scheduler, self._watching, self._version = db, scheduler, watching, version
        self._context = copy_context()

    def describe(self) -> list[Metric]:
        """Nothing is looked at when the collector is registered."""
        return []

    def collect(self) -> Iterator[Metric]:
        yield _gauge("info", "The release Central runs.", ("version",), [((self._version,), 1)])
        looked = True
        try:
            yield from self._context.copy().run(self._look)
        except Exception as error:      # the type alone: a driver's message may carry a connection string
            looked = False
            log.warning("a look for metrics failed (%s)", type(error).__name__)
        yield _gauge("look_ok", "1: this scrape could read Central's database.", (), [((), looked)])
        scheduler = self._scheduler()
        yield _gauge("scheduler_running", "1: the scheduler ticks when it should.", (), [((), scheduler.status in _WELL)])
        yield _gauge("scheduler_step_ok", "0: this step of the scheduler fails.", ("step",),
                     [((name.value,), step.status != "failing") for name, step in scheduler.steps.items()])
        yield _gauge("problem_watch_ok", "0: nobody is told of problems, because the watch of them fails.", (),
                     [((), self._watching()["status"] != "failing")])

    def _look(self) -> list[Metric]:
        scheduler = self._scheduler()
        with self._db.read_snapshot() as conn:
            look = fleet_look_in(conn, scheduler, now=_CLOCK.now_in(conn))
            readings = stated_values(latest_values_in(conn, HOST_LINE, HOST_METRICS_KEY, of_players=False),
                                     decode_host_metrics_state, "host metrics")
            frames = conn.execute("SELECT f.name, coalesce(s.word, s.setup, 'unknown') AS word FROM frames f "
                                  "LEFT JOIN frame_status s ON s.frame_id = f.id ORDER BY f.id").fetchall()
            problems = conn.execute("SELECT layer, count(*) AS n FROM problems WHERE ended_at IS NULL "
                                    "GROUP BY layer ORDER BY layer").fetchall()
            waiting = conn.execute("SELECT count(*) AS n FROM problem_messages WHERE next_try_at IS NOT NULL").fetchone()["n"]
        return [*_nodes(look, readings),
                _gauge("frame_status", "1 for each Frame's word now.", ("frame", "word"),
                       [((name, word), count) for (name, word), count in _counted(frames).items()]),
                _gauge("problems_open", "Problems that are not over, by what they are of.", ("layer",),
                       [((row["layer"],), row["n"]) for row in problems]),
                _gauge("messages_waiting", "Messages about problems still to be sent.", (), [((), waiting)])]


def _counted(frames: Iterable[Any]) -> dict[tuple[str, str], int]:
    """Frames by name and word: two Frames of one name are one series, counted."""
    counted: dict[tuple[str, str], int] = {}
    for frame in frames:
        key = (frame["name"], frame["word"])
        counted[key] = counted.get(key, 0) + 1
    return counted


def _nodes(look: FleetLook, readings: dict[str, tuple[float, HostMetricsState]]) -> list[Metric]:
    """A Node that is not reached has only `node_online` 0: what it said last is not what is so now."""
    online = [node for node in look.nodes if node.layers.node.reach == "online"]
    return [
        _gauge("node_online", "1: Central hears the Node.", ("node", "serial"),
               [((node.name, node.serial), node in online) for node in look.nodes]),
        _gauge("node_info", "The release the Node runs.", ("node", "serial", "version"),
               [((node.name, node.serial, node.layers.node.version or "unknown"), 1) for node in online]),
        _gauge("player_running", "1: the Node's Player runs and answers.", ("node", "serial"),
               [((node.name, node.serial), node.layers.player.state is PlayerWord.RUNNING) for node in online]),
        _gauge("node_reading", "What the Node measures of itself, in its own names and units.",
               ("node", "serial", "reading", "source", "unit"),
               [((node.name, node.serial, metric.name, metric.source, metric.unit), metric.value) for node in online
                if node.device_id in readings for metric in readings[node.device_id][1].metrics])]


def serve_metrics(collector: CentralCollector, port: int, address: str = "0.0.0.0") -> tuple[int, Callable[[], None]]:
    """Answer scrapes on `port` (0: any free one) from a thread of their own, with the process's memory and
    CPU beside `collector`; the port, and what ends it. OSError when the port is taken."""
    registry = CollectorRegistry()
    ProcessCollector(registry=registry)
    PlatformCollector(registry=registry)
    registry.register(collector)
    server, thread = start_http_server(port, addr=address, registry=registry)

    def stop() -> None:
        server.shutdown()
        server.server_close()
        thread.join()
    return server.server_port, stop


__all__ = ["METRICS_PORT_ENV", "CentralCollector", "metrics_port", "serve_metrics"]
