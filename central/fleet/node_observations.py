"""The fleet host read (G12): each Node's host line (decision 0034, S4a), its layers in their own words,
who needs a person, and Central's own state (decision 0038); and the device read's host part."""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from central.db import Database, DatabaseTransactionClock
from central.fleet.central_layer import CentralFacts, central_layer
from central.fleet.device_fence import standing_in
from central.fleet.needs_you import needs_you, needs_you_count
from central.fleet.node_bus_presence import bus_links_in, hub_state_in
from central.fleet.node_layers import node_layers_in, port_frames_in
from central.fleet.pi_reboot import newest_reboot_in, reboots_under_way_in
from central.fleet.player_restart import restarts_under_way_in
from central.frame_status.policy import CONTINUATION_LIMIT_SECONDS
from central.infra.node_link_latest import latest_by_key_in, latest_values_in, stated_values
from central.infra.planning_outcome_store import PgPlanningOutcome
from central.infra.player_versions import installs_restarting_in
from central.scheduler import SchedulerFacts
from contracts.node_host_facts import decode_host_facts_state
from contracts.node_link import node_name
from contracts.node_observation import decode_host_metrics_state
from contracts.node_state import HOST_FACTS_KEY, HOST_LINE, HOST_METRICS_KEY
from contracts.wire_codec import plain

# Every active Node that a boot offer gave a serial (a demo Player's has none: it is no hardware).
_NODES_SQL: Final = ("SELECT device_id,serial FROM devices WHERE retired_at IS NULL AND serial IS NOT NULL "
                     "ORDER BY device_id")
_CLOCK: Final = DatabaseTransactionClock()
_METRICS, _FACTS = (HOST_LINE, HOST_METRICS_KEY), (HOST_LINE, HOST_FACTS_KEY)


def host_facts_in(conn) -> dict[str, dict]:
    """device id -> the facts its host line states now (`HostFactsState` as plain values; absent:
    none stated), in the caller's transaction: the Releases page's running base, Central's state's
    addresses."""
    return {device_id: plain(facts) for device_id, (_, facts)
            in stated_values(latest_values_in(conn, *_FACTS, of_players=False), decode_host_facts_state, "host facts").items()}


def host_line_in(conn, device_id: str) -> dict | None:
    """The device read's host part: `received_at`, when Central recorded the newest metrics or facts
    its host line states; None when it states neither. A Node's start is its own statement's
    (`NodeLayerView.boot`)."""
    stated = [latest.recorded_at for key in (HOST_METRICS_KEY, HOST_FACTS_KEY)
              for latest in latest_values_in(conn, HOST_LINE, key, device_id=device_id, of_players=False)
              if not latest.removed]
    return {"received_at": max(stated)} if stated else None


def _name(serial: str) -> str:
    """The Node's one name (contracts/node_link.py `node_name`); a serial no boot could have claimed is
    shown as it is."""
    try:
        return node_name(serial)
    except ValueError:
        return serial


class NodeObservations:
    def __init__(self, db: Database, scheduler: Callable[[], SchedulerFacts]) -> None:
        """`scheduler`: how Central's scheduler stands now (central/app.py)."""
        self.db, self._scheduler = db, scheduler

    def fleet_hosts(self) -> dict:
        """The fleet host read (G12), one statement per read under one read-only snapshot. Each active
        Node's serial and `name`, the metrics and facts its host line states (`host` and `facts`, each with
        when Central recorded it), its layers in their own words (`layers`: `NodeLayersView`, decision 0038)
        and what a person is needed for there (`needs_you`); beside `devices`, Central's own state
        (`central`: `CentralLayerView`) and how many rows need a person (`needs_you`: `NeedsYouCount`).
        `read_at` is the database's clock, the one every receipt here was stamped by. No fleet or device
        lock is taken, so a held lock never blocks this read."""
        scheduler = self._scheduler()
        with self.db.read_snapshot() as conn:
            read_at = _CLOCK.now_in(conn)
            nodes = conn.execute(_NODES_SQL).fetchall()
            latest = latest_by_key_in(conn, (_METRICS, _FACTS), of_players=False)
            frames = port_frames_in(conn, now=read_at)
            layers = node_layers_in(conn, bus_links_in(conn, [node["device_id"] for node in nodes]), frames)
            under_way = reboots_under_way_in(conn) | restarts_under_way_in(conn) | installs_restarting_in(conn, scheduler.now)
            (hub, hub_since), planning = hub_state_in(conn), PgPlanningOutcome.read_in(conn)
        metrics = {device_id: {"received_at": at, **plain(sample)} for device_id, (at, sample)
                   in stated_values(latest[_METRICS], decode_host_metrics_state, "host metrics").items()}
        # `first_received_at`: the host puts its facts only when they change.
        facts = {device_id: {"first_received_at": at, **plain(values)} for device_id, (at, values)
                 in stated_values(latest[_FACTS], decode_host_facts_state, "host facts").items()}
        needs = {device_id: needs_you(view, frames.get(device_id, {}), request_under_way=device_id in under_way)
                 for device_id, view in layers.items()}
        central = central_layer(CentralFacts(
            scheduler=scheduler, hub=hub, hub_since=hub_since, planning=planning,
            nodes=[(view, frames.get(device_id, {})) for device_id, view in layers.items()]),
            continuation_limit=CONTINUATION_LIMIT_SECONDS)
        return {"read_at": read_at, "central": central.model_dump(mode="json"),
                "needs_you": needs_you_count(needs.values(), central).model_dump(mode="json"),
                "devices": [{"device_id": node["device_id"], "serial": node["serial"], "name": _name(node["serial"]),
                             "host": metrics.get(node["device_id"]), "facts": facts.get(node["device_id"]),
                             "layers": layers[node["device_id"]].model_dump(mode="json"),
                             "needs_you": [need.model_dump(mode="json") for need in needs[node["device_id"]]]}
                            for node in nodes]}

    def status(self, device_id: str) -> dict:
        """The device read: the host part from the host line only (`host_line_in`), the box's boot
        claims (its boot offers) and its newest reboot (`NodeRebootView`, None when none is kept); no session, producer, admission,
        observation sample, manager preparation or display exchange. `read_at` is
        the database's clock, the one the host line and the reboot's steps were stamped by (R10)."""
        with self.db.read_snapshot() as conn:
            generation = standing_in(conn, device_id).active_generation()
            now = _CLOCK.now_in(conn)
            claims = conn.execute("SELECT kernel_boot_id,offer_id,created_at,refusal FROM node_boot_offers "
                "WHERE device_id=%s AND device_generation=%s ORDER BY created_at DESC,offer_id LIMIT 64",
                (device_id, generation)).fetchall()
            boot_claims = [{"kernel_boot_id": str(item["kernel_boot_id"]), "offer_id": str(item["offer_id"]),
                "first_received_at": item["created_at"], "offer_refusal": item["refusal"],
                "physical_identity": "unverified"} for item in claims]
            return {"boot_claims": boot_claims,
                    "device_id": device_id, "device_generation": generation, "read_at": now,
                    "host": host_line_in(conn, device_id),
                    "reboot": newest_reboot_in(conn, device_id).model_dump(mode="json")["reboot"],
                    "physical_output": "unknown"}
