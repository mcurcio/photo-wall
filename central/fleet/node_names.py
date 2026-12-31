"""What a Node is called, everywhere Central names one (decision 0061): the name a person gave it; else the
Frames it feeds ("Fireplace Node", "Hall and Stairs Node"); else, feeding none, its serial's own name
(contracts/node_link.py `node_name`, "Node 28d0c1"). The one home of that rule: every view serves the name
this module answers, and no reader makes one of its own.

Two Nodes in use are never called the same, ignoring case. A person cannot give a name another Node is called
by (`called_by_another_in`); a Frame connected or renamed later can still make one, and then the Node nobody
named says its whole serial too ("Hall Node (1000000028d0c1)")."""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from central.db import Database
from contracts.node_link import node_name

# Each Node, a retired one's too, with the Frames on its ports in the ports' order.
_NODES_SQL: Final = (
    "SELECT d.device_id, d.serial, d.name, d.retired_at IS NULL AS in_use, "
    "coalesce(array_agg(f.name ORDER BY f.output_id) FILTER (WHERE f.id IS NOT NULL), '{}') AS frames "
    "FROM devices d LEFT JOIN frames f ON f.device_id = d.device_id GROUP BY d.device_id")


@dataclass(frozen=True, slots=True)
class NamedNode:
    """One Node: the name a person gave it (None: none), and the Frames it feeds, in its ports' order."""
    device_id: str
    serial: str | None
    given: str | None
    frames: Sequence[str] = ()
    in_use: bool = True


@dataclass(frozen=True, slots=True)
class NodeName:
    """What a Node is called, and the name a person gave it (None: none)."""
    called: str
    given: str | None


def node_names(nodes: Iterable[NamedNode]) -> dict[str, NodeName]:
    """device id -> its name, over every Node at once: whether a name is one Node's alone is a fact of them all."""
    nodes = tuple(nodes)
    plain = {node.device_id: _plain(node) for node in nodes}
    in_use = Counter(plain[node.device_id].casefold() for node in nodes if node.in_use)
    return {node.device_id: NodeName(called=_alone(node, plain[node.device_id], in_use), given=node.given) for node in nodes}


def _plain(node: NamedNode) -> str:
    """Its name before anyone else's is looked at. A serial no boot could have claimed is shown as it is; a
    Node with none (a demo Player's) is named by its device id."""
    if node.given is not None:
        return node.given
    if node.frames:
        return f"{' and '.join(node.frames)} Node"
    if node.serial is None:
        return f"Node {node.device_id}"
    try:
        return node_name(node.serial)
    except ValueError:
        return node.serial


def _alone(node: NamedNode, name: str, in_use: Mapping[str, int]) -> str:
    shared = node.in_use and node.given is None and in_use[name.casefold()] > 1
    return f"{name} ({node.serial or node.device_id})" if shared else name


def node_names_in(conn: Any) -> dict[str, NodeName]:
    """device id -> its name, for every Node Central has a record of, in the caller's transaction and one
    statement."""
    return node_names(NamedNode(row["device_id"], row["serial"], row["name"], row["frames"], row["in_use"])
                      for row in conn.execute(_NODES_SQL).fetchall())


def node_names_now(db: Database) -> dict[str, NodeName]:
    """`node_names_in` in a transaction of its own."""
    with db.transaction() as conn:
        return node_names_in(conn)


def called_by_another_in(conn: Any, device_id: str, name: str) -> bool:
    """Whether another Node in use is called `name` now, ignoring case."""
    rows = conn.execute(_NODES_SQL).fetchall()
    return any(_plain(NamedNode(row["device_id"], row["serial"], row["name"], row["frames"])).casefold() == name.casefold()
               for row in rows if row["in_use"] and row["device_id"] != device_id)


__all__ = ["NamedNode", "NodeName", "called_by_another_in", "node_names", "node_names_in", "node_names_now"]
