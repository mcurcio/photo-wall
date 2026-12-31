"""What a Node is called, everywhere Central names one (decision 0061): the name a person gave it; else the
Frames it feeds ("Fireplace Node", "Hall and Stairs Node"); else, feeding none, its serial's own name
(contracts/node_link.py `node_name`, "Node 28d0c1"). The one home of that rule: every view serves the name
this module answers, and no reader makes one of its own."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from contracts.node_link import node_name

# Each Node, a retired one's too, with the Frames on its ports in the ports' order.
_NAMES_SQL: Final = (
    "SELECT d.device_id, d.serial, d.name, "
    "coalesce(array_agg(f.name ORDER BY f.output_id) FILTER (WHERE f.id IS NOT NULL), '{}') AS frames "
    "FROM devices d LEFT JOIN frames f ON f.device_id = d.device_id GROUP BY d.device_id")


def node_called(given: str | None, frames: Sequence[str], *, serial: str | None, device_id: str) -> str:
    """The Node's one name. `frames`: the names of the Frames it feeds, in its ports' order. A serial no boot
    could have claimed is shown as it is; a Node with none (a demo Player's) is named by its device id."""
    if given is not None:
        return given
    if frames:
        return f"{' and '.join(frames)} Node"
    if serial is None:
        return f"Node {device_id}"
    try:
        return node_name(serial)
    except ValueError:
        return serial


def node_names_in(conn: Any) -> dict[str, str]:
    """device id -> what the Node is called, for every Node Central has a record of, in the caller's
    transaction and one statement."""
    return {row["device_id"]: node_called(row["name"], row["frames"], serial=row["serial"], device_id=row["device_id"])
            for row in conn.execute(_NAMES_SQL).fetchall()}


__all__ = ["node_called", "node_names_in"]
