"""Presence: whether Central's hub holds each Node's leaf, as FleetHub's last look that reached the
hub saw it (E3d S4; 0017 Open item "Presence"; leaf state only, $SRV.PING deferred: E-E3D-CUT-8),
and whether the hub's last look reached it at all. FleetHub writes both (`central.fleet.node_bus_hub`)
and the operator reads serve them, through this module, the one owner of the presence columns of
`node_links` (linked, linked_changed_at; migration 119) and of `singletons` 'hub_reachability'. Each is written only when it changes (decision 0034, class A),
so how fresh the hub's state is comes from the worker's queue heartbeat (`worker_running_in`):
Central's bus task runs in that process.

`node_reach` is the one judge of whether a Node is online to Central (decision 0038): a linked leaf is not
enough, since what Central keeps may be an earlier start's until the Node's fleet link has read its
bus (`reached_pipes`, written by central/infra/node_link_store.py). Until then a linked Node reads Can't
tell, never Offline: its leaf is back (after the hub or the Node's network returned) and Central has not
read it yet. Offline is a leaf the hub does not hold, by a look that saw the whole hub (FleetHub records
no leaf gone at its first look at a hub that came back: central/fleet/node_bus_hub.py). A Frame's status
asks it too, and says it cannot reach the Node whenever it is `offline`; the Position trial reads `linked`
alone. When Central last heard the Node (`last_heard`) is Central's own time of the newest statement it
recorded from it (node_states' `recorded_at`, any line), never when the hub noticed its leaf go. The same
rule per pipe: a Player's Frame reports, on the show pipe, count only once that pipe has been read since
the Node started (`frames_read`), so an earlier start's report is never a word for now. It never
gates anything, and it asks nothing of the bus, so Central's web process reads it without a connection to
it. Each write here wakes the scheduler (central/infra/node_statement_wakes.py), which keeps every Frame's
status."""
from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Final, Literal, TypedDict

from pydantic import BaseModel, ConfigDict

from central.db import DatabaseTransactionClock, TransactionClock
from central.infra.node_statement_wakes import notify_node_statement_in
from central.infra.runtime import worker_running_in
from central.infra.singletons import Singleton
from contracts.node_link import Pipe


class HubReachability(BaseModel):
    """`singletons` 'hub_reachability': whether FleetHub's last look reached the hub. Written
    only when it changes."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    reachable: bool


HUB_REACHABILITY: Final[Singleton[HubReachability]] = Singleton("hub_reachability", HubReachability)
_CLOCK: Final = DatabaseTransactionClock()

HubState = Literal["no_hub", "worker_stopped", "unreachable", "reachable"]


class BusLink(TypedDict):
    linked: bool | None          # node_links.linked; None never looked at
    last_heard: float | None     # Central's time of the Node's newest statement it recorded; None: none kept
    hub: HubState
    reached: bool                # the fleet link has read the Node's bus since it started (`reached_pipes`)
    frames_read: bool            # the show link has too: the Player's line, with its Frame reports


NodeReach = Literal["online", "offline", "cant_tell"]


def node_reach(link: BusLink) -> NodeReach:
    """Central's own side down (no hub, its worker stopped, the hub unreachable), the hub never looked, or
    linked and not read yet: `cant_tell`; linked and reached: `online`; its leaf not held: `offline`."""
    if link["hub"] != "reachable" or link["linked"] is None:
        return "cant_tell"
    if not link["linked"]:
        return "offline"
    return "online" if link["reached"] else "cant_tell"


def hub_state_in(conn) -> tuple[HubState, float | None]:
    """How Central's side stands to every Node now, judged as `bus_links_in` says, and when the hub's
    reachability last changed (None: no hub)."""
    stored = HUB_REACHABILITY.read_in(conn)
    if stored is None:
        return "no_hub", None
    if not worker_running_in(conn):
        return "worker_stopped", stored.changed_at
    return "reachable" if stored.value.reachable else "unreachable", stored.changed_at


def bus_links_in(conn, device_ids: Collection[str]) -> dict[str, BusLink]:
    """Each device's presence row, when Central recorded its newest statement, and the hub's state, judged in this order: no
    'hub_reachability' row → "no_hub"; `not worker_running_in(conn)` → "worker_stopped";
    reachable False → "unreachable"; else "reachable". Read-only."""
    hub, _ = hub_state_in(conn)
    rows = {row["device_id"]: (row["linked"], row["reached"], row["frames_read"])
            for row in conn.execute("SELECT device_id,linked,%s = ANY(reached_pipes) AS reached,"
                                    "%s = ANY(reached_pipes) AS frames_read FROM node_links WHERE device_id = ANY(%s)",
                                    (Pipe.FLEET.value, Pipe.SHOW.value, list(device_ids))).fetchall()}
    heard = {row["device_id"]: float(row["heard"]) for row in conn.execute(
        "SELECT device_id, max(recorded_at) AS heard FROM node_states WHERE device_id = ANY(%s) GROUP BY device_id",
        (list(device_ids),)).fetchall()}
    links = {}
    for device_id in device_ids:
        linked, reached, frames_read = rows.get(device_id, (None, False, False))
        links[device_id] = BusLink(linked=linked, last_heard=heard.get(device_id), hub=hub, reached=reached,
                                   frames_read=frames_read)
    return links


def record_presence_in(conn, linked: Mapping[str, bool], now: float) -> None:
    """Each device of `linked` ({device_id: Central's hub holds its leaf}) whose state differs from
    its `node_links` row's, or that has never been looked at, written with `now` (the worker's
    clock) as its linked_changed_at; a device with no `node_links` row gets one (audit by
    "central", on the database's clock). Nothing else: the rows are read first, so a look that
    changed nothing writes nothing and takes no transaction id (an upsert's conflict would lock the
    row even when its WHERE refuses the update)."""
    stored = {row["device_id"]: row["linked"]
              for row in conn.execute("SELECT device_id,linked FROM node_links "
                                      "WHERE device_id = ANY(%s)", (list(linked),)).fetchall()}
    changed = [(device_id, state, now) for device_id, state in linked.items()
               if stored.get(device_id) is not state]
    if not changed:
        return
    notify_node_statement_in(conn)
    at = _CLOCK.now_in(conn)
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO node_links(device_id,linked,linked_changed_at,created_at,created_by,changed_at,"
            "changed_by) VALUES (%s,%s,%s,%s,'central',%s,'central') "
            "ON CONFLICT(device_id) DO UPDATE SET linked=EXCLUDED.linked,"
            "linked_changed_at=EXCLUDED.linked_changed_at,changed_at=EXCLUDED.changed_at,"
            "changed_by=EXCLUDED.changed_by "
            "WHERE node_links.linked IS DISTINCT FROM EXCLUDED.linked",
            [(device_id, state, when, at, at) for device_id, state, when in changed])


def record_hub_reachable_in(conn, reachable: bool, *, times: TransactionClock) -> None:
    """`HUB_REACHABILITY.write_in(conn, HubReachability(reachable=reachable), by="central",
    times=times)`: a write only when it changes."""
    before = HUB_REACHABILITY.read_in(conn)
    if before is None or before.value.reachable is not reachable:
        notify_node_statement_in(conn)
    HUB_REACHABILITY.write_in(conn, HubReachability(reachable=reachable), by="central", times=times)


__all__ = ["HUB_REACHABILITY", "BusLink", "HubReachability", "HubState", "NodeReach", "bus_links_in",
           "hub_state_in", "node_reach", "record_hub_reachable_in", "record_presence_in"]
