"""A Node's layers as Central reads them (decision 0038): the Node's own statement (the host line's
`node`, contracts/node_state.py) and its Player's (the apps line's `player`, contracts/node_player.py),
each in the words its own layer states. Central judges neither: it reads them by the one rule every
reader reads them by (contracts/layers.py `layer_word`, `node_wrong`), and the one fact it adds is its own, whether
it reaches the Node (central/fleet/node_bus_presence.py `node_reach`).

What is kept of a Node that is not reached is what it last said, so nothing but its reach is shown: a
version, a run or a note comes back when the Node states it again.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from typing import Any, Final

from central.fleet.node_bus_presence import BusLink, NodeReach, bus_links_in, node_reach
from central.infra.node_link_latest import latest_values_in
from contracts.layers import (
    NodeWrong,
    PlayerNote,
    PlayerStopped,
    PlayerWord,
    layer_word,
    node_wrong,
)
from contracts.models import Instant, Model
from contracts.node_player import (
    APPS_LINE,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    PlayerState,
    decode_player_state,
)
from contracts.node_state import (
    HOST_LINE,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    BootId,
    NodeState,
    StartStep,
    decode_node_state,
)

log = logging.getLogger(__name__)

# A Node's statement and when Central recorded it (the database's clock).
StatedNode = tuple[Instant, NodeState]
# A Player's statement and when Central recorded it (the database's clock).
StatedPlayer = tuple[Instant, PlayerState]


class NodeLayerView(Model):
    """The Node: whether Central reaches it, and what it states of itself: its release, this start of
    it, its kind and how far its start got (each None unless online and stated), and what is `wrong`
    with it (`cant_tell` unless online and stated)."""
    reach: NodeReach
    version: str | None
    boot: BootId | None
    kind: str | None
    start: StartStep | None
    wrong: NodeWrong


class PlayerLayerView(Model):
    """The Player in its starter's words: `why_stopped`, `notes` and `version` beside them, and
    `since`, when Central recorded the statement; none of the four unless the Node is online and states its Player."""
    state: PlayerWord
    why_stopped: PlayerStopped | None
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
    heard = node if online else None
    since, stated = player if online and player is not None else (None, None)
    return NodeLayersView(
        node=NodeLayerView(reach=reach, version=None if heard is None else heard.version,
                           boot=None if heard is None else heard.boot, kind=None if heard is None else heard.kind,
                           start=None if heard is None else heard.start,
                           wrong=node_wrong(None if node is None else node.wrong, reached=online)),
        player=PlayerLayerView(state=layer_word(PlayerWord, None if stated is None else stated.state, reached=online),
                               why_stopped=None if stated is None else stated.why_stopped,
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
    return _heard(conn, device_id, kept_player_in)


def _heard[T](conn: Any, device_id: str, kept_in: Callable[[Any, str], tuple[float, T] | None]) -> T | None:
    if node_reach(bus_links_in(conn, [device_id])[device_id]) != "online":
        return None
    kept = kept_in(conn, device_id)
    return None if kept is None else kept[1]


def kept_node_in(conn: Any, device_id: str) -> StatedNode | None:
    """The Node's own statement as `kept_player_in` reads its Player's."""
    return _stated_in(conn, HOST_LINE, HOST_NODE_KEY, decode_node_state, "node statement", device_id).get(device_id)


def heard_node_in(conn: Any, device_id: str) -> NodeState | None:
    """The Node's own statement as `heard_player_in` reads its Player's."""
    return _heard(conn, device_id, kept_node_in)


# The device's records of one layer's statements since a time (one `%s` each for the device, the
# record's subject and the time).
_STATEMENTS_SQL: Final = ("SELECT data, recorded_at FROM events WHERE kind = 'record' AND device_id = %s "
                          "AND subject = %s AND recorded_at >= %s ORDER BY recorded_at, id")


def _statements_in[T](conn: Any, device_id: str, since: float, subject: str, decode: Callable[[bytes], T],
                      what: str, kept: tuple[float, T] | None) -> list[tuple[float, T]]:
    """A layer's statements recorded since `since`, oldest first (one that does not decode is logged and
    skipped), and the `kept` one when no record holds its value (its record was lost)."""
    statements = []
    for row in conn.execute(_STATEMENTS_SQL, (device_id, subject, since)).fetchall():
        try:
            statements.append((float(row["recorded_at"]), decode(bytes(row["data"] or b""))))
        except ValueError:
            log.warning("%s of %s not decoded", what, device_id)
    if kept is not None and all(value != kept[1] for _, value in statements):
        statements.append(kept)
        statements.sort(key=lambda each: each[0])
    return statements


def player_statements_in(conn: Any, device_id: str, since: float) -> list[StatedPlayer]:
    """What the Player stated since `since`, oldest first."""
    return _statements_in(conn, device_id, since, f"{APPS_LINE}.{PLAYER_STATE_RECORD}", decode_player_state,
                          "player statement", kept_player_in(conn, device_id))


def node_statements_in(conn: Any, device_id: str, since: float) -> list[StatedNode]:
    """What the Node stated of itself since `since`, oldest first."""
    return _statements_in(conn, device_id, since, f"{HOST_LINE}.{HOST_NODE_RECORD}", decode_node_state,
                          "node statement", kept_node_in(conn, device_id))


__all__ = ["NodeLayerView", "NodeLayersView", "PlayerLayerView", "StatedNode", "StatedPlayer", "heard_node_in",
           "heard_player_in", "kept_node_in", "kept_player_in", "node_layers", "node_layers_in", "node_statements_in",
           "player_statements_in"]
