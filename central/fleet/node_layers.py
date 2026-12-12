"""A Node's layers as Central reads them (decision 0038): the Node's own statement (the host line's
`node`, contracts/node_state.py), its Player's (the apps line's `player`, contracts/node_player.py), and
each HDMI port's and its Display's (the display line's, contracts/node_ports.py), in the words its
own layer states. Central judges none: it reads them by the one rule every reader reads them by
(contracts/layers.py `layer_word`, `node_wrong`), and why nothing is drawn on a port by the one order
of fault (central/fleet/nothing_drawn.py). The facts it adds are its own: whether it reaches the Node
(central/fleet/node_bus_presence.py `node_reach`), which Frame it placed on a port, and whether it
wants that Display off now (central/infra/why_store.py `wanted_powers_in`).

What is kept of a Node that is not reached is what it last said, so nothing but its reach is shown: a
version, a run or a note comes back when the Node states it again.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

from central.fleet.node_boot import offered_releases_in
from central.fleet.node_bus_presence import BusLink, NodeReach, bus_links_in, node_reach
from central.fleet.nothing_drawn import port_shows
from central.infra.frame_report_store import frame_reports_in
from central.infra.node_link_latest import (
    LatestValue,
    StateKey,
    latest_by_key_in,
    latest_values_in,
    stated_values,
)
from central.infra.why_store import wanted_powers_in
from contracts.fault_order import FaultLayer
from contracts.layers import (
    DisplayWord,
    NodeWrong,
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortConnection,
    PortPicture,
    PortReason,
    layer_word,
    node_wrong,
)
from contracts.models import Instant, Model
from contracts.node_link import STORE_LINES
from contracts.node_output import OUTPUT_IDS, Power, PowerResult, encode_set_time
from contracts.node_player import (
    APPS_LINE,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    PlayerState,
    decode_player_state,
)
from contracts.node_ports import (
    DisplayState,
    PortState,
    decode_display_state,
    decode_port_state,
    display_state_key,
    port_state_key,
)
from contracts.node_state import (
    HOST_LINE,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    BootId,
    FrameReport,
    NodeState,
    OutputId,
    StartStep,
    decode_node_state,
)

log = logging.getLogger(__name__)

# Each a layer's statement and when Central recorded it (the database's clock).
StatedNode = tuple[Instant, NodeState]
StatedPlayer = tuple[Instant, PlayerState]
StatedPort = tuple[Instant, PortState]
StatedDisplay = tuple[Instant, DisplayState]
_DISPLAY_LINE: Final = STORE_LINES["display"].name


class NodeLayerView(Model):
    """The Node: whether Central reaches it, and what it states of itself: its release, this start of
    it, its kind and how far its start got (each None unless online and stated), and what is `wrong`
    with it (`cant_tell` unless online and stated). `since`: when Central recorded that statement.
    `last_heard`: while it is offline, Central's time of its last read of the Node that the Node's bus
    answered (`BusLink.last_heard`; None: none kept). `offered_release`: the release Central offered at its last boot (its boot
    offer's base tag), Central's own record, which names what an older release that states no version runs
    (None: Central offered it none)."""
    reach: NodeReach
    version: str | None
    boot: BootId | None
    kind: str | None
    start: StartStep | None
    wrong: NodeWrong
    since: Instant | None
    last_heard: Instant | None
    offered_release: str | None


class PlayerLayerView(Model):
    """The Player in its starter's words: `why_stopped`, `notes` and `version` beside them, and
    `since`, when Central recorded the statement; none of the four unless the Node is online and states its Player."""
    state: PlayerWord
    why_stopped: PlayerStopped | None
    notes: tuple[PlayerNote, ...]
    version: str | None
    since: Instant | None


class NoPictureView(Model):
    """Why nothing is drawn on a connected port: the first explanation in the one order of fault
    (contracts/fault_order.py), also before the wall shows it. `layer` says whose statement it is and
    `reason` is that layer's own word for it (None: nothing on the Node says why). `overdue`: it has
    lasted the allowed time, so the wall shows it. `since`: from when there was no picture, by the Node's
    own clock, as its card shows it (a set time, never compared with another clock; None: not stated)."""
    layer: FaultLayer
    reason: PlayerWord | PlayerNote | PortReason | PlayerReason | None
    overdue: bool
    since: str | None = None


class DisplayIdentityView(Model):
    """The Display as its EDID states it (contracts/node_output.py `DisplayIdentity`)."""
    maker: str
    product: int
    name: str
    serial: str | None


class DisplayLayerView(Model):
    """The Display on a port, in its own last answer's words. `last_answered` is the Node's own set
    time, shown and never compared; `identity` stays while the Node is not reached (the display last
    seen there)."""
    state: DisplayWord
    last_answered: str | None
    identity: DisplayIdentityView | None
    drops_signal_when_off: bool
    last_power_change: PowerResult | None
    since: Instant | None


class PortLayerView(Model):
    """One HDMI port. `no_picture` None: a picture is on it, not connected, or not known. `meant_off`: Central wants
    the Display there off now (False with no Frame on the port)."""
    output_id: OutputId
    state: PortConnection
    picture_size: tuple[int, int] | None
    no_picture: NoPictureView | None
    meant_off: bool
    since: Instant | None
    display: DisplayLayerView


class NodeLayersView(Model):
    """A Node's layers, the one order of fault's: the Node, its Player, then each HDMI port Central or
    the Node knows, by its id, with the Display on it."""
    node: NodeLayerView
    player: PlayerLayerView
    ports: tuple[PortLayerView, ...]


@dataclass(frozen=True, slots=True)
class PortFrame:
    """The Frame Central placed on a port: whether Central wants its Display off now, and the Player's
    report of the Frame as it is placed now (None: none)."""
    frame_id: str
    name: str
    meant_off: bool
    report: FrameReport | None


def node_layers(link: BusLink, node: StatedNode | None, player: StatedPlayer | None, ports: Mapping[str, StatedPort],
                displays: Mapping[str, StatedDisplay], frames: Mapping[str, PortFrame],
                known: Collection[str], *, offered: str | None) -> NodeLayersView:
    """PURE. The layers' views from the Node's link and what each layer states (None or absent:
    nothing, or nothing that decodes). `ports`, `displays` and `frames` are by port id; `known`: the
    ports Central has a record of, listed whether the Node states them or not; `offered`: the release
    Central offered at the Node's last boot."""
    reach = node_reach(link)
    online = reach == "online"
    node_since, heard = node if online and node is not None else (None, None)
    since, stated = player if online and player is not None else (None, None)
    return NodeLayersView(
        node=NodeLayerView(reach=reach, version=None if heard is None else heard.version,
                           boot=None if heard is None else heard.boot, kind=None if heard is None else heard.kind,
                           start=None if heard is None else heard.start,
                           wrong=node_wrong(None if heard is None else heard.wrong, reached=online), since=node_since,
                           last_heard=link["last_heard"] if reach == "offline" else None, offered_release=offered),
        player=PlayerLayerView(state=layer_word(PlayerWord, None if stated is None else stated.state, reached=online),
                               why_stopped=None if stated is None else stated.why_stopped,
                               notes=() if stated is None else stated.notes,
                               version=None if stated is None else stated.version, since=since),
        ports=tuple(_port(output_id, online, ports.get(output_id), displays.get(output_id), frames.get(output_id),
                          stated) for output_id in sorted({*known, *ports, *displays})))


def _port(output_id: str, online: bool, port: StatedPort | None, display: StatedDisplay | None,
          frame: PortFrame | None, player: PlayerState | None) -> PortLayerView:
    """One port's view; `player`: the Player's statement while the Node is online."""
    since, stated = port if online and port is not None else (None, None)
    return PortLayerView(
        output_id=output_id, state=layer_word(PortConnection, None if stated is None else stated.connection, reached=online),
        picture_size=None if stated is None else stated.picture_size, no_picture=_no_picture(player, stated, frame),
        meant_off=frame is not None and frame.meant_off, since=since, display=_display(online, display))


def _no_picture(player: PlayerState | None, port: PortState | None, frame: PortFrame | None) -> NoPictureView | None:
    """The first explanation for a port with a screen and no picture (a cable out is its connection's
    word, and an unstated port has none): it states that it draws nothing, or the Player
    states a reason for the Frame there. The Player draws a black ground where it has no photo, so the
    port alone reads drawn then. A fault that leaves the last picture standing is its own layer's word,
    never a reason here."""
    if port is None or port.connection is PortConnection.DISCONNECTED:
        return None
    found = port_shows(player, port, None if frame is None else frame.report)
    if port.picture is not PortPicture.NOTHING and all(one.layer is not FaultLayer.FRAME for one in found):
        return None
    if not found:
        return None
    first = found[0]
    return NoPictureView(layer=first.layer, reason=first.reason, overdue=first.code is not None,
                         since=None if first.since is None else encode_set_time(int(first.since)))


def _display(online: bool, display: StatedDisplay | None) -> DisplayLayerView:
    since, stated = display if online and display is not None else (None, None)
    identity = None if display is None else display[1].identity       # kept: which display it was does not go stale
    return DisplayLayerView(
        state=layer_word(DisplayWord, None if stated is None else stated.state, reached=online),
        last_answered=None if stated is None else stated.last_answered,
        identity=None if identity is None else DisplayIdentityView(
            maker=identity.maker, product=identity.product, name=identity.name, serial=identity.serial),
        drops_signal_when_off=stated is not None and stated.drops_signal_when_off,
        last_power_change=None if stated is None else stated.last_power_change, since=since)


def _stated_by_port[T](latest: Mapping[StateKey, Iterable[LatestValue]], key_of: Callable[[str], str],
                       decode: Callable[[bytes], T], what: str) -> dict[str, dict[str, tuple[float, T]]]:
    """device id -> port id -> `stated_values`'s answer for the display line's key of that port."""
    ports: dict[str, dict[str, tuple[float, T]]] = {}
    for output_id in OUTPUT_IDS:
        for device_id, found in stated_values(latest[_DISPLAY_LINE, key_of(output_id)], decode, what).items():
            ports.setdefault(device_id, {})[output_id] = found
    return ports


def _stated_layers(latest: Mapping[StateKey, Iterable[LatestValue]]) -> tuple[
        dict[str, StatedPlayer], dict[str, dict[str, StatedPort]], dict[str, dict[str, StatedDisplay]]]:
    """The Players', the ports' and the Displays' statements in `latest`, each by device id."""
    return (stated_values(latest[_PLAYER], decode_player_state, "player statement"),
            _stated_by_port(latest, port_state_key, decode_port_state, "port statement"),
            _stated_by_port(latest, display_state_key, decode_display_state, "display statement"))


_NODE, _PLAYER = (HOST_LINE, HOST_NODE_KEY), (APPS_LINE, PLAYER_STATE_KEY)
_PORTS = tuple((_DISPLAY_LINE, port_state_key(output_id)) for output_id in OUTPUT_IDS)
_DISPLAYS = tuple((_DISPLAY_LINE, display_state_key(output_id)) for output_id in OUTPUT_IDS)


@dataclass(frozen=True, slots=True)
class HeardNode:
    """What a Node states of its Player, ports and Displays now: empty unless it is online."""
    reach: NodeReach
    player: PlayerState | None = None
    ports: Mapping[str, PortState] = MappingProxyType({})
    displays: Mapping[str, DisplayState] = MappingProxyType({})


def heard_layers_in(conn: Any, links: Mapping[str, BusLink]) -> dict[str, HeardNode]:
    """Each Node of `links` (`bus_links_in`'s) as it is heard, in the caller's transaction and one
    statement: what a Node said before it went is never answered."""
    latest = latest_by_key_in(conn, (_PLAYER, *_PORTS, *_DISPLAYS), of_players=False)
    players, ports, displays = _stated_layers(latest)
    found = {}
    for device_id, link in links.items():
        reach = node_reach(link)
        found[device_id] = HeardNode(reach) if reach != "online" else HeardNode(
            reach, players[device_id][1] if device_id in players else None,
            {output_id: state for output_id, (_, state) in ports.get(device_id, {}).items()},
            {output_id: state for output_id, (_, state) in displays.get(device_id, {}).items()})
    return found


_FRAMES_SQL: Final = "SELECT id, name, device_id, output_id, generation FROM frames WHERE device_id IS NOT NULL"
_PORTS_SQL: Final = "SELECT device_id, array_agg(output_id) AS output_ids FROM outputs WHERE device_id = ANY(%s) GROUP BY device_id"


def port_frames_in(conn: Any, *, now: float) -> dict[str, dict[str, PortFrame]]:
    """device id -> port id -> the Frame Central placed there, in the caller's transaction; `now` is the
    database's clock, the one the power holds are stamped by."""
    rows = conn.execute(_FRAMES_SQL).fetchall()
    wanted, reports = wanted_powers_in(conn, [row["id"] for row in rows], now=now), frame_reports_in(conn)
    found: dict[str, dict[str, PortFrame]] = {}
    for row in rows:
        recorded = reports.get(row["device_id"])
        found.setdefault(row["device_id"], {})[row["output_id"]] = PortFrame(
            frame_id=row["id"], name=row["name"], meant_off=wanted.get(row["id"]) is Power.OFF,
            report=None if recorded is None else recorded.of(row["id"], row["generation"], row["output_id"]))
    return found


def node_layers_in(conn: Any, links: Mapping[str, BusLink],
                   frames: Mapping[str, Mapping[str, PortFrame]]) -> dict[str, NodeLayersView]:
    """The layers now of each Node of `links` (`bus_links_in`'s), in the caller's transaction; `frames` is
    `port_frames_in`'s."""
    latest = latest_by_key_in(conn, (_NODE, _PLAYER, *_PORTS, *_DISPLAYS), of_players=False)     # one statement
    nodes = stated_values(latest[_NODE], decode_node_state, "node statement")
    players, ports, displays = _stated_layers(latest)
    known = {row["device_id"]: row["output_ids"] for row in conn.execute(_PORTS_SQL, (list(links),)).fetchall()}
    offered = offered_releases_in(conn, list(links))
    return {device_id: node_layers(link, nodes.get(device_id), players.get(device_id), ports.get(device_id, {}),
                                   displays.get(device_id, {}), frames.get(device_id, {}), known.get(device_id, ()),
                                   offered=offered.get(device_id))
            for device_id, link in links.items()}


def kept_player_in(conn: Any, device_id: str) -> StatedPlayer | None:
    """The Player's statement Central keeps of `device_id`, the Node reached or not, with when Central
    recorded it. `heard_player_in` is what is known of the Player now."""
    return stated_values(latest_values_in(conn, *_PLAYER, device_id=device_id, of_players=False), decode_player_state,
                   "player statement").get(device_id)


def heard_player_in(conn: Any, device_id: str) -> PlayerState | None:
    """The Player's statement while its Node is online; None when it is not, or states none."""
    return _heard(conn, device_id, kept_player_in)


def _heard[T](conn: Any, device_id: str, kept_in: Callable[[Any, str], tuple[float, T] | None]) -> T | None:
    if node_reach(bus_links_in(conn, [device_id])[device_id]) != "online":
        return None
    kept = kept_in(conn, device_id)
    return None if kept is None else kept[1]


def kept_nodes_in(conn: Any, device_id: str | None = None) -> dict[str, StatedNode]:
    """Each Node's own statement as `kept_player_in` reads its Player's, by device id (only `device_id`'s)."""
    return stated_values(latest_values_in(conn, *_NODE, device_id=device_id, of_players=False), decode_node_state,
                         "node statement")


def kept_node_in(conn: Any, device_id: str) -> StatedNode | None:
    """The one of `kept_nodes_in`."""
    return kept_nodes_in(conn, device_id).get(device_id)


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


__all__ = ["DisplayIdentityView", "DisplayLayerView", "HeardNode", "NoPictureView", "NodeLayerView", "NodeLayersView", "PlayerLayerView",
           "PortFrame", "PortLayerView", "StatedDisplay", "StatedNode", "StatedPlayer", "StatedPort", "heard_layers_in",
           "heard_node_in", "heard_player_in", "kept_node_in", "kept_nodes_in", "kept_player_in", "node_layers", "node_layers_in", "node_statements_in", "player_statements_in", "port_frames_in"]
