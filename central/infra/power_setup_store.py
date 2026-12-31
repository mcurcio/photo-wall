"""Which Pis do not hold the power setup Central asks them to (decision 0059).

Central keeps no copy per Pi: a Pi's setup is worked out from the stored policy, house and bindings
(rules/power_setup.py `setup_of`), here as in the document Central sends (central/infra/display_store.py
`output_documents`), and Central's link puts it again on a Pi whose bus started anew, so a Pi Central
boots has its setup back with its first link.

`PgPowerReach` compares that with what each Pi states it holds, read from the Pi's own statement
(central/infra/node_link_latest.py, decision 0042) and judged reachable by `node_reach`:

- no Frame of it is bound, or its statement wants the same from now on: not listed;
- offline: listed, whatever it last stated is older or not known (Central started since);
- online and stating another setup: listed as not taken yet;
- online and stating none: an older release, which follows the times Central sends it: not listed;
- Central cannot tell whether it reaches the Pi: listed, unless no hub is set up.
"""
from __future__ import annotations

from typing import Any, Final

from central.db import Database, TransactionClock
from central.fleet.node_bus_presence import bus_links_in, node_reach
from central.infra.house_store import house_time_in
from central.infra.node_link_latest import latest_values_in, stated_values
from central.infra.power_store import power_policy_in
from central.power.views import UnreachedNode, UnreachedWhy
from contracts.node_power import POWER_SETUP_KEY, decode_power_setup
from rules.power_setup import same_setup, setup_of

_DISPLAY_LINE: Final = "display"


class PgPowerReach:
    """central.power.ports PowerReach over PostgreSQL and what the Pis state."""

    def __init__(self, db: Database, *, times: TransactionClock) -> None:
        self._db, self._times = db, times

    def unreached(self) -> tuple[UnreachedNode, ...]:
        with self._db.transaction() as conn:
            return _unreached_in(conn, self._times.now_in(conn))


def _unreached_in(conn: Any, now: float) -> tuple[UnreachedNode, ...]:
    """Every enrolled Pi with a Frame that Central has not seen take its setup, by device id."""
    frames: dict[str, list[str]] = {}
    for row in conn.execute("SELECT f.id, f.device_id FROM frames f JOIN devices d ON d.device_id=f.device_id "
                            "WHERE d.retired_at IS NULL ORDER BY f.device_id, f.id").fetchall():
        frames.setdefault(row["device_id"], []).append(row["id"])
    if not frames:
        return ()
    policy, house = power_policy_in(conn, now), house_time_in(conn)
    links = bus_links_in(conn, frames)
    stated = stated_values(latest_values_in(conn, _DISPLAY_LINE, POWER_SETUP_KEY, of_players=False),
                           decode_power_setup, "power setup")
    found = []
    for device_id, frame_ids in frames.items():
        _, held = stated.get(device_id, (None, None))
        if held is not None and same_setup(held, setup_of(policy, house, frame_ids, now), now):
            continue
        link = links[device_id]
        reach = node_reach(link)
        why: UnreachedWhy = "offline" if reach == "offline" else "waiting" if reach == "online" else "cant-tell"
        if (why == "waiting" and held is None) or link["hub"] == "no_hub":
            continue
        found.append(UnreachedNode(device_id=device_id, frame_ids=tuple(frame_ids), why=why))
    return tuple(found)


__all__ = ["PgPowerReach"]
