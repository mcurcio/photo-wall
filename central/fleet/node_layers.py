"""A Node's layers as Central reads them (decision 0038): the Node's own statement (the host line's
`node`, contracts/node_state.py) and its Player's (the apps line's `player`, contracts/node_player.py),
each in the words its own layer states. Central judges neither: it reads them by the one rule every
reader reads them by (contracts/layers.py `layer_word`), and the one fact it adds is its own, whether
it reaches the Node (central/fleet/node_bus_presence.py `node_reach`).

What is kept of a Node that is not reached is what it last said, so nothing but its reach is shown: a
version, a run or a note comes back when the Node states it again.
"""
from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Any

from central.fleet.node_bus_presence import BusLink, NodeReach, bus_links_in, node_reach
from central.infra.node_link_latest import latest_values_in
from contracts.layers import PlayerNote, PlayerWord, layer_word
from contracts.models import Instant, Model
from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY, PlayerState, decode_player_state
from contracts.node_state import HOST_LINE, HOST_NODE_KEY, BootId, NodeState, decode_node_state

# A Player's statement and when Central recorded it (the database's clock).
StatedPlayer = tuple[Instant, PlayerState]


class NodeLayerView(Model):
    """The Node: whether Central reaches it, and the release and boot it states (None unless online
    and stated)."""
    reach: NodeReach
    version: str | None
    boot: BootId | None


class PlayerLayerView(Model):
    """The Player in its starter's words: `notes` and `version` beside them, and `since`, when Central
    recorded the statement; none of the three unless the Node is online and states its Player."""
    state: PlayerWord
    notes: tuple[PlayerNote, ...]
    version: str | None
    since: Instant | None


class NodeLayersView(Model):
    node: NodeLayerView
    player: PlayerLayerView


def node_layers(link: BusLink, node: NodeState | None, player: StatedPlayer | None) -> NodeLayersView:
    """PURE. The two layers' views from the Node's link and what each layer states (None: nothing, or
    nothing that decodes)."""
    reach = node_reach(link)
    online = reach == "online"
    since, stated = player if online and player is not None else (None, None)
    return NodeLayersView(
        node=NodeLayerView(reach=reach, version=node.version if online and node is not None else None,
                           boot=node.boot if online and node is not None else None),
        player=PlayerLayerView(state=layer_word(PlayerWord, None if stated is None else stated.state, reached=online),
                               notes=() if stated is None else stated.notes,
                               version=None if stated is None else stated.version, since=since))


def _stated_in[T](conn: Any, line: str, key: str, decode: Callable[[bytes], T], what: str,
                  device_id: str | None = None) -> dict[str, tuple[float, T]]:
    """device id -> (when Central recorded it, the statement); one that does not decode is logged and
    counts as not stated."""
    stated = {}
    for latest in latest_values_in(conn, line, key, device_id=device_id, of_players=False):
        value = latest.decoded(decode, what)
        if value is not None:
            stated[latest.device_id] = (latest.recorded_at, value)
    return stated


def node_layers_in(conn: Any, device_ids: Collection[str]) -> dict[str, NodeLayersView]:
    """`device_ids`' layers now, in the caller's transaction."""
    links = bus_links_in(conn, device_ids)
    nodes = _stated_in(conn, HOST_LINE, HOST_NODE_KEY, decode_node_state, "node statement")
    players = _stated_in(conn, APPS_LINE, PLAYER_STATE_KEY, decode_player_state, "player statement")
    return {device_id: node_layers(link, nodes.get(device_id, (None, None))[1], players.get(device_id))
            for device_id, link in links.items()}


def kept_player_in(conn: Any, device_id: str) -> StatedPlayer | None:
    """The Player's statement Central keeps of `device_id`, the Node reached or not, with when Central
    recorded it. `heard_player_in` is what is known of the Player now."""
    return _stated_in(conn, APPS_LINE, PLAYER_STATE_KEY, decode_player_state, "player statement",
                      device_id).get(device_id)


def heard_player_in(conn: Any, device_id: str) -> PlayerState | None:
    """The Player's statement while its Node is online; None when it is not, or states none."""
    if node_reach(bus_links_in(conn, [device_id])[device_id]) != "online":
        return None
    kept = kept_player_in(conn, device_id)
    return None if kept is None else kept[1]


__all__ = ["NodeLayerView", "NodeLayersView", "PlayerLayerView", "StatedPlayer", "heard_player_in", "kept_player_in",
           "node_layers", "node_layers_in"]
