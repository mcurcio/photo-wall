"""The fleet host read (G12): each Node's host line (decision 0034, S4a), its layers in their own words,
who needs a person, and Central's own state (decision 0038); and the device read's host part."""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from central.db import Database, DatabaseTransactionClock
from central.fleet.central_layer import CentralFacts, central_layer
from central.fleet.device_fence import standing_in
from central.fleet.host_thresholds import thresholds_document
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
from contracts.node_boot import parse_node_boot_offer
from contracts.node_host_facts import decode_host_facts_state
from contracts.node_link import node_name
from contracts.node_observation import decode_host_metrics_state
from contracts.node_state import HOST_FACTS_KEY, HOST_LINE, HOST_METRICS_KEY
from contracts.wire_codec import plain

# G12 (console DDD §63), one statement per read: every active Node that a boot offer gave a serial (a demo
# Player's has none: it is no hardware) in its current generation and its newest boot offer that carried an offer (Central's offer: its base tag). The host's metrics and
# facts are its line's (`fleet_hosts_in`).
_FLEET_HOSTS_SQL = (
    "SELECT d.device_id,d.serial,co.offer_payload FROM devices d "
    "LEFT JOIN LATERAL (SELECT offer_payload FROM node_boot_offers WHERE device_id=d.device_id "
    "AND device_generation=d.generation AND offer_payload IS NOT NULL "
    "ORDER BY created_at DESC,offer_id DESC LIMIT 1) co ON true "
    "WHERE d.retired_at IS NULL AND d.serial IS NOT NULL ORDER BY d.device_id")
_CLOCK: Final = DatabaseTransactionClock()
_METRICS, _FACTS = (HOST_LINE, HOST_METRICS_KEY), (HOST_LINE, HOST_FACTS_KEY)


def host_facts_in(conn) -> dict[str, dict]:
    """device id -> the facts its host line states now (`HostFactsState` as plain values; absent:
    none stated), in the caller's transaction: the Releases page's running base, Central's state's
    addresses."""
    return {device_id: plain(facts) for device_id, (_, facts)
            in stated_values(latest_values_in(conn, *_FACTS, of_players=False), decode_host_facts_state, "host facts").items()}


def fleet_hosts_in(conn) -> dict:
    """G12 inside the caller's transaction: every active box's serial (its claim at boot), the metrics
    and facts its host line states (decision 0034, S4a: `host` and `facts`, each with when Central
    recorded it), Central's offer's base (`boot`), its presence on Central's hub (`bus_link`: the console's
    silence) and the numbers-only thresholds; `read_at` is the database's clock, the clock every
    `received_at` here was stamped by (`bus_link.changed_at` is the worker's). A Frame's status reads
    this at every tick, so what only Hardware shows is `NodeObservations.fleet_hosts`'s to add."""
    read_at = _CLOCK.now_in(conn)
    rows = conn.execute(_FLEET_HOSTS_SQL).fetchall()
    bus_links = bus_links_in(conn, [row["device_id"] for row in rows])
    latest = latest_by_key_in(conn, (_METRICS, _FACTS), of_players=False)
    metrics = stated_values(latest[_METRICS], decode_host_metrics_state, "host metrics")
    facts = stated_values(latest[_FACTS], decode_host_facts_state, "host facts")
    devices = []
    for row in rows:
        host = None
        if row["device_id"] in metrics:
            received_at, sample = metrics[row["device_id"]]
            host = {"received_at": received_at, **plain(sample)}
        stated = None
        if row["device_id"] in facts:
            # `base_tag` is the node's own record of its base: a host report, served beside
            # `boot.base_tag` (Central's offer), never merged with it. `first_received_at`: when
            # Central recorded these values (the host puts them only when they change).
            received_at, values = facts[row["device_id"]]
            stated = {"first_received_at": received_at, **plain(values)}
        boot = None
        if row["offer_payload"] is not None:
            boot = {"base_tag": parse_node_boot_offer(bytes(row["offer_payload"])).base.tag}
        devices.append({"device_id": row["device_id"], "serial": row["serial"], "host": host,
                        "boot": boot, "facts": stated,
                        "bus_link": bus_links[row["device_id"]]})
    return {"read_at": read_at, "thresholds": thresholds_document(), "devices": devices}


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
        """G12 under one read-only snapshot: `fleet_hosts_in`, with each device's `name`, its layers in
        their own words (`layers`: `NodeLayersView`, decision 0038) and what a person is needed for there
        (`needs_you`), and beside `devices` Central's own state (`central`: `CentralLayerView`) and how
        many rows need a person (`needs_you`: `NeedsYouCount`). No fleet or device lock is taken, so a
        held lock never blocks this read."""
        scheduler = self._scheduler()
        with self.db.read_snapshot() as conn:
            read = fleet_hosts_in(conn)
            devices = read["devices"]
            frames = port_frames_in(conn, now=read["read_at"])
            layers = node_layers_in(conn, {device["device_id"]: device["bus_link"] for device in devices}, frames)
            under_way = reboots_under_way_in(conn) | restarts_under_way_in(conn) | installs_restarting_in(conn, scheduler.now)
            (hub, hub_since), planning = hub_state_in(conn), PgPlanningOutcome.read_in(conn)
        needs = {device_id: needs_you(view, frames.get(device_id, {}), request_under_way=device_id in under_way)
                 for device_id, view in layers.items()}
        central = central_layer(CentralFacts(
            scheduler=scheduler, hub=hub, hub_since=hub_since, planning=planning,
            nodes=[(view, frames.get(device_id, {})) for device_id, view in layers.items()]),
            continuation_limit=CONTINUATION_LIMIT_SECONDS)
        return {**read, "central": central.model_dump(mode="json"),
                "needs_you": needs_you_count(needs.values(), central).model_dump(mode="json"),
                "devices": [{**device, "name": _name(device["serial"]),
                             "layers": layers[device["device_id"]].model_dump(mode="json"),
                             "needs_you": [need.model_dump(mode="json") for need in needs[device["device_id"]]]}
                            for device in devices]}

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
