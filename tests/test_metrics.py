"""Central's metrics as Prometheus scrapes them (decision 0052, central/infra/metrics.py), over real HTTP.

Mutation probes: read Nodes in the server's own thread's context -> the online Node reads 0; keep an offline
Node's readings -> its row fails; let a look's failure through -> the scrape is a 500."""
from __future__ import annotations

import urllib.request
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from support.devices import seed_device
from support.node_statements import (
    central_mirror,
    forget_central_mirror,
    node_says,
    node_state,
    on_the_hub,
    player_says,
    player_state,
    read_by_central,
    says,
)
from test_registry import ADMIN, frame

from central.app import create_app
from central.content_catalog.catalog import device_id_for_serial
from central.infra.metrics import METRICS_PORT_ENV, CentralCollector, metrics_port, serve_metrics
from central.infra.node_link_latest import read_from
from central.scheduler import JobName, SchedulerFacts, SchedulerStatus, StepHealth
from contracts.layers import PlayerWord
from contracts.node_link import node_name
from contracts.node_observation import HostMetricsState, encode_host_metrics_state, valid_metrics
from contracts.node_state import HOST_LINE, HOST_METRICS_KEY

SERIAL, AWAY = "10000000e0e0e001", "10000000e0e0e002"
STEPS = {JobName.PLANNING: StepHealth("ok", None, 5.0, None), JobName.STATUS: StepHealth("failing", 1.0, 0.5, "x")}


def _facts() -> SchedulerFacts:
    return SchedulerFacts(SchedulerStatus.DEGRADED, STEPS, 10.0)


@contextmanager
def _scrape(collector):
    port, stop = serve_metrics(collector, 0, "127.0.0.1")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=10) as answer:
            yield answer.read().decode().splitlines()
    finally:
        stop()


@pytest.mark.db
def test_a_scrape_says_what_the_pages_say(registry):
    with registry.db.transaction() as conn:
        for serial in (SERIAL, AWAY):
            seed_device(conn, device_id_for_serial(serial), serial)
    on_the_hub(registry, SERIAL)
    on_the_hub(registry, AWAY, linked=False)
    for serial in (SERIAL, AWAY):
        node_says(registry, node_state(serial))
        says(registry, serial, HOST_LINE, HOST_METRICS_KEY, encode_host_metrics_state(
            HostMetricsState(valid_metrics((("soc_temperature", 81.5, "celsius", "host_core"),)))))
        read_by_central(registry, serial)
    player_says(registry, SERIAL, player_state(PlayerWord.STOPPED))
    frame(registry, "hall")
    # As the web process does: its own copy of what Nodes state, set for its own context alone.
    mirror = central_mirror()
    forget_central_mirror()
    undo = read_from(mirror)
    try:
        collector = CentralCollector(registry.db, _facts, lambda: {"status": "ok"}, "1.2.3")
    finally:
        undo()
    node = f'node="{node_name(SERIAL)}",serial="{SERIAL}"'
    with _scrape(collector) as lines:
        for expected in ('photo_wall_info{version="1.2.3"} 1.0', "photo_wall_look_ok 1.0", "photo_wall_scheduler_running 1.0",
                         'photo_wall_scheduler_step_ok{step="planning"} 1.0', 'photo_wall_scheduler_step_ok{step="status"} 0.0',
                         "photo_wall_problem_watch_ok 1.0", "photo_wall_messages_waiting 0.0",
                         f"photo_wall_node_online{{{node}}} 1.0", f"photo_wall_player_running{{{node}}} 0.0",
                         f'photo_wall_node_online{{node="{node_name(AWAY)}",serial="{AWAY}"}} 0.0',
                         f'photo_wall_node_info{{{node},version="v1.2.3"}} 1.0',
                         f'photo_wall_node_reading{{node="{node_name(SERIAL)}",reading="soc_temperature",serial="{SERIAL}",source="host_core",unit="celsius"}} 81.5'):
            assert expected in lines
        assert any(line.startswith("process_resident_memory_bytes ") for line in lines)
        assert [line for line in lines if AWAY in line and not line.startswith("photo_wall_node_online")] == []
        assert any(line.startswith("photo_wall_frame_status{") and line.endswith(" 1.0") for line in lines)


def test_a_look_that_fails_is_said_and_the_rest_still_answers(caplog):
    class Gone:
        def read_snapshot(self):
            raise RuntimeError("postgresql://user:secret@host")
    with _scrape(CentralCollector(Gone(), _facts, lambda: {"status": "failing"}, "1")) as lines:
        assert {"photo_wall_look_ok 0.0", "photo_wall_scheduler_running 1.0", "photo_wall_problem_watch_ok 0.0"} <= set(lines)
        assert not any("photo_wall_node" in line for line in lines)
    assert "secret" not in caplog.text and "RuntimeError" in caplog.text


@pytest.mark.db
def test_central_serves_them_only_when_the_deployment_names_a_port(registry, monkeypatch):
    import central.app as app_module
    served, stopped = [], []

    def serve(collector, port):
        served.append(port)
        return port, lambda: stopped.append(port)
    monkeypatch.setattr(app_module, "serve_metrics", serve)
    with TestClient(create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)) as client:
        assert served == [] and client.get("/metrics").status_code == 404
    monkeypatch.setenv(METRICS_PORT_ENV, "9464")
    with TestClient(create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)):
        assert served == [9464] and stopped == []
    assert stopped == [9464]


@pytest.mark.parametrize("value, port", [(None, None), ("", None), ("9464", 9464)])
def test_the_port_is_read_as_a_port(value, port):
    assert metrics_port(value) == port


@pytest.mark.parametrize("value", ["0", "65536", "-1", "http", " 80", "٣"])
def test_anything_else_stops_central_at_its_start(value):
    with pytest.raises(ValueError, match=METRICS_PORT_ENV):
        metrics_port(value)
