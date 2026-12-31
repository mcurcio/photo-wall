"""The fleet host read (G12): each Node's host line (decision 0034, S4a), its layers in their own words,
who needs a person, and Central's own state (decision 0038); and the device read's host part."""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from central.db import Database, DatabaseTransactionClock
from central.fleet.device_fence import standing_in
from central.fleet.fleet_look import fleet_look_in
from central.fleet.needs_you import needs_you_count
from central.fleet.pi_reboot import newest_reboot_in
from central.infra.node_link_latest import latest_by_key_in, latest_values_in, stated_values
from central.scheduler import SchedulerFacts
from contracts.node_host_facts import decode_host_facts_state
from contracts.node_observation import decode_host_metrics_state
from contracts.node_state import HOST_FACTS_KEY, HOST_LINE, HOST_METRICS_KEY
from contracts.wire_codec import plain

_CLOCK: Final = DatabaseTransactionClock()
_METRICS, _FACTS = (HOST_LINE, HOST_METRICS_KEY), (HOST_LINE, HOST_FACTS_KEY)


def host_facts_in(conn) -> dict[str, dict]:
    """device id -> the facts its host line states now (`HostFactsState` as plain values; absent:
    none stated), in the caller's transaction: Central's state's addresses."""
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


class NodeObservations:
    def __init__(self, db: Database, scheduler: Callable[[], SchedulerFacts]) -> None:
        """`scheduler`: how Central's scheduler stands now (central/app.py)."""
        self.db, self._scheduler = db, scheduler

    def fleet_hosts(self) -> dict:
        """The fleet host read (G12), one statement per read under one read-only snapshot. Each active
        Node's serial, `name` and `given_name` (null: no person named it), the metrics and facts its host line states (`host` and `facts`, each with
        when Central recorded it), its layers in their own words (`layers`: `NodeLayersView`, decision 0038)
        and what a person is needed for there (`needs_you`); beside `devices`, Central's own state
        (`central`: `CentralLayerView`) and how many rows need a person (`needs_you`: `NeedsYouCount`).
        `read_at` is the database's clock, the one every receipt here was stamped by. No fleet or device
        lock is taken, so a held lock never blocks this read."""
        scheduler = self._scheduler()
        with self.db.read_snapshot() as conn:
            read_at = _CLOCK.now_in(conn)
            latest = latest_by_key_in(conn, (_METRICS, _FACTS), of_players=False)
            look = fleet_look_in(conn, scheduler, now=read_at)
        metrics = {device_id: {"received_at": at, **plain(sample)} for device_id, (at, sample)
                   in stated_values(latest[_METRICS], decode_host_metrics_state, "host metrics").items()}
        # `first_received_at`: the host puts its facts only when they change.
        facts = {device_id: {"first_received_at": at, **plain(values)} for device_id, (at, values)
                 in stated_values(latest[_FACTS], decode_host_facts_state, "host facts").items()}
        return {"read_at": read_at, "central": look.central.model_dump(mode="json"),
                "needs_you": needs_you_count([node.needs for node in look.nodes], look.central).model_dump(mode="json"),
                "devices": [{"device_id": node.device_id, "serial": node.serial, "name": node.name,
                             "given_name": node.given_name,
                             "host": metrics.get(node.device_id), "facts": facts.get(node.device_id),
                             "layers": node.layers.model_dump(mode="json"),
                             "needs_you": [need.model_dump(mode="json") for need in node.needs]}
                            for node in look.nodes]}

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
