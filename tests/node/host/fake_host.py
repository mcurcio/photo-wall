"""A HostRunner whose edges are scripted: the sampler, the boot stage records' directory and PID1's failed
units. What it states goes to the caller's line."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from appliance.host.host_runner import HostRunner
from appliance.kernel.node_start import NodeStart
from contracts.node_state import HOST_METRICS_EVERY, NodeState

NODE = NodeState(serial="serial-h", version="v2.1.0", boot="6f1c2a5e-0d3b-4f0e-9a51-2b7c8d9e0f10")
NOWHERE = Path("/nonexistent/photo-wall-boot-stage")
UPTIME = ("uptime", 1000, "seconds")


def unread():
    raise ValueError("failed_units_unreadable")


def sampler(*metrics, facts=None, throttling=(), memory=(), work=(), clock="synchronised") -> SimpleNamespace:
    return SimpleNamespace(sample=lambda: (UPTIME, *metrics), throttling=lambda: throttling, memory_rows=lambda: memory,
                           work_rows=lambda: work, facts=lambda: dict(facts or {}), wall_clock=lambda: clock)


def host_runner(line, *, monotonic=lambda: 100.0, stages=NOWHERE, units=unread, node=NODE, **read) -> HostRunner:
    """`line`: a HostLine or anything with some of its methods (the others say nothing)."""
    if isinstance(line, dict):
        line = SimpleNamespace(**{name: line.get(name, lambda state: None) for name in ("node", "metrics", "facts")})
    runner = HostRunner(line, node, monotonic=monotonic,
                        start=NodeStart(units_every_s=HOST_METRICS_EVERY, directory=stages, units=units,
                                        monotonic=monotonic))
    runner.sampler = sampler(*read.pop("metrics", ()), **read)
    runner.watchdog_bootstatus = NOWHERE / "bootstatus"
    return runner
