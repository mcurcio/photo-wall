"""One look at the whole fleet, typed: every enrolled Node's layers in their own words, what a person is
needed for there, and Central's own state, all of one committed state. Hardware serves it
(central/fleet/node_observations.py `fleet_hosts`) and the watch of problems judges by it
(central/infra/problem_store.py): one composition, so the page and a message never disagree."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from central.fleet.central_layer import CentralFacts, CentralLayerView, central_layer
from central.fleet.needs_you import NeedsYou, needs_you
from central.fleet.node_bus_presence import bus_links_in, hub_state_in
from central.fleet.node_layers import NodeLayersView, PortFrame, node_layers_in, port_frames_in
from central.fleet.node_names import node_called
from central.fleet.pi_reboot import reboots_under_way_in
from central.fleet.player_restart import restarts_under_way_in
from central.frame_status.policy import CONTINUATION_LIMIT_SECONDS
from central.infra.planning_outcome_store import PgPlanningOutcome
from central.infra.player_versions import WentBack, installs_restarting_in, went_back_in
from central.scheduler import SchedulerFacts

# Every active Node that a boot offer gave a serial (a demo Player's has none: it is no hardware).
_NODES_SQL: Final = ("SELECT device_id,serial,name FROM devices WHERE retired_at IS NULL AND serial IS NOT NULL "
                     "ORDER BY device_id")

WENT_BACK_SECONDS: Final = 86400.0     # how long a Node that went back is something to tell a person


@dataclass(frozen=True, slots=True)
class NodeLook:
    """One Node. `name`: what it is called (central/fleet/node_names.py), and `given_name` the one a person gave
    it (None: none). `frames`: the Frame on each of its ports, by port id. `under_way`: a reboot, a restart or
    an Install is taking it down by itself for a limited time. `went_back`: Central put it back to an earlier
    version in the last WENT_BACK_SECONDS (decision 0053)."""
    device_id: str
    serial: str
    name: str
    given_name: str | None
    layers: NodeLayersView
    frames: Mapping[str, PortFrame]
    needs: tuple[NeedsYou, ...]
    under_way: bool
    went_back: WentBack | None = None


@dataclass(frozen=True, slots=True)
class FleetLook:
    nodes: tuple[NodeLook, ...]
    central: CentralLayerView


def fleet_look_in(conn: Any, scheduler: SchedulerFacts, *, now: float) -> FleetLook:
    """The look in the caller's transaction, one statement per read. `now` is the database's clock."""
    nodes = conn.execute(_NODES_SQL).fetchall()
    frames = port_frames_in(conn, now=now)
    layers = node_layers_in(conn, bus_links_in(conn, [node["device_id"] for node in nodes]), frames)
    under_way = reboots_under_way_in(conn) | restarts_under_way_in(conn) | installs_restarting_in(conn, scheduler.now)
    went_back = went_back_in(conn, scheduler.now - WENT_BACK_SECONDS)
    (hub, hub_since), planning = hub_state_in(conn), PgPlanningOutcome.read_in(conn)
    central = central_layer(CentralFacts(
        scheduler=scheduler, hub=hub, hub_since=hub_since, planning=planning,
        nodes=[(view, frames.get(device_id, {})) for device_id, view in layers.items()]),
        continuation_limit=CONTINUATION_LIMIT_SECONDS)
    return FleetLook(central=central, nodes=tuple(NodeLook(
        device_id=device_id, serial=node["serial"], given_name=node["name"], layers=layers[device_id],
        name=node_called(node["name"], [frame.name for _, frame in sorted(frames.get(device_id, {}).items())],
                         serial=node["serial"], device_id=device_id),
        frames=frames.get(device_id, {}), under_way=device_id in under_way, went_back=went_back.get(device_id),
        needs=needs_you(layers[device_id], frames.get(device_id, {}), request_under_way=device_id in under_way))
        for node in nodes for device_id in (node["device_id"],)))


__all__ = ["FleetLook", "NodeLook", "fleet_look_in"]
