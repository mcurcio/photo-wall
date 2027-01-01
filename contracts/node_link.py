"""The Node's leaf link: the names both ends derive on their own, and the subject contract of the leaf
(decision 0017, C4/C5/C18, API6).

Both ends read this module. Fleet's hub generator turns it into the hub's accounts and user
permissions, the shipped node-bus.conf repeats it literally (the config test binds the two), and the
Node API library and Central's sessions take their inbox prefix, numbers and fit check from it.
Nothing here crosses a wire except the user names, which both sides derive from the serial.

The leaf rule (erratum E-W1-LEAF-1): nothing crosses the leaf toward the hub except replies to
Central, the WALL mirror's own consumer API and flow control (LEAF_EXPORTS). Central reaches into the
Node only on LEAF_IMPORTS: the Node's JetStream API, acknowledgements, service discovery, component
methods (`<component>.method.<name>`) and the mirror's deliveries. The hub enforces both lists on the
Node's leaf user, and Central may subscribe only to two-token-deep inboxes under CENTRAL_INBOX_PREFIX,
so no Node stream can push to it. A Node program built on `nodeapi` publishes on no export, so it
queues nothing toward a stalled hub: the leaf carries only what Central's own requests and pulls asked
for. A raw client can still publish on an export, aim a JetStream API reply at Central's inbox or churn
subscriptions on an import; that is out of scope (R16), never normal operation, and a restart of the
bus clears it (erratum E-W1-CONS-3; the local deny list L3 is gone, E3b design §12).

The buffer rule (owner steer 2026-10-06, errata E-W1-BUF-2, E-W1-TD-4) needs no number here: every
stream, bucket and mirror is a JetStream limits stream with discard old, built only by `nodeapi`;
event buffers drop their oldest when full, sticky documents are never full. The numbers both ends
bind are the leaf's largest message, the largest stored one, the Node's store, stream, consumer and
pending caps, and the bus's memory fence the memory store must fit (E3b design §6, E-W1-CONS-2).
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

NODE_DOMAIN: Final = "node"                  # every Node bus's JetStream domain; Central reaches it as $JS.node.API
HUB_DOMAIN: Final = "hub"                    # the hub's JetStream domain; only the wall-wide account uses JetStream there
WALL_ACCOUNT: Final = "WALL"                 # the hub account holding the wall-wide stream (API6)
WALL_STREAM: Final = "WALL"                  # its one stream, latest per subject; each Node keeps a mirror of it
WALL_STREAM_BYTES: Final = 512 * 1024        # max_bytes of the hub stream AND of every Node mirror (one number)
WALL_API_PREFIX: Final = "ACC.WALL.API"      # a Node account's import prefix for WALL's consumer API
WALL_DELIVER_PREFIX: Final = "DELIVER.WALL"  # the mirror's delivery prefix, the same in every Node account
WALL_WRITER_USER: Final = "central-wall"     # Central's user in WALL; a selector, not a secret
# The boot origin's path prefix routed to the hub's leaf listener (E3d/E4): a Node's leaf dials
# `<origin>/photo-wall/bus/leafnode` (nats-server appends `/leafnode`), over ws for an http origin and
# wss for https, with the origin's host and port unchanged (erratum E-E3C-CUT-5).
LEAF_PATH: Final = "photo-wall/bus"

NODE_BUS_PORT: Final = 4222                                # the bus's client port on 127.0.0.1, on every Node
NODE_BUS_URL: Final = f"nats://127.0.0.1:{NODE_BUS_PORT}"  # what every Node component and the local UI dial

# The Node's read-only door (the Home Assistant system design, 2026-10-16; 0017 C3 amended): the bus's
# WebSocket listener on the home network, `ws://<the Pi's address>:NODE_DOOR_PORT`. A client there
# lands, with no credentials, in NODE_READER_USER, whose permissions the Node's server holds: it may
# only ask for one stored message at a time (NODE_READER_PUBLISH) and hear the replies
# (NODE_READER_SUBSCRIBE), so any other publish, a write or a JetStream change included, is refused
# by the server, never by the client's restraint. The reader has an account of its own,
# NODE_DOOR_ACCOUNT, which imports API's one request as a service (NODE_READER_IMPORTS: API's subject
# -> the reader's, under NODE_DOOR_API_PREFIX, as WALL's consumer API is imported under
# WALL_API_PREFIX): every reply lands in the reader's account, so a reply subject the reader names can
# never make JetStream or a local program publish into API (a confused deputy). A reader asks through
# nats-py's JetStream context with prefix NODE_DOOR_API_PREFIX. Local programs keep the loopback client port, and
# the local user is admitted only there (LOCAL_CONNECTIONS), and the reader only at the door
# (DOOR_CONNECTIONS). The Pi's own page (appliance/page, decision 0055) has a user and an account of
# its own, NODE_PAGE_USER, by name on the loopback port: it reads what the reader may, and may call the methods
# of NODE_PAGE_METHODS (decision 0061), so the server refuses the page every write and every other method. The
# door's account imports no method: a reply subject the reader names would reach it. What switches a
# display for the Pi (decision 0065; Home Assistant, through Galleria) comes to the door by name as
# NODE_SWITCH_USER, in an account of its own, NODE_SWITCH_ACCOUNT, which imports NODE_SWITCH_METHODS and no
# read: it may say what its switch did and nothing else. Its name is no secret, as nothing at the door is: whoever
# is on the home network could say a switch followed when it did not, and could switch nothing. node-bus.conf repeats these literally and its config test binds the two; the
# door's port arrives as $PHOTO_WALL_BUS_DOOR_PORT (appliance/boot/bus_environment.py), so tests run
# several Nodes on one machine. A reader checks it reached the Pi it meant by the server name the
# door's INFO carries (`bus_server_name`): an address that moved reads unavailable, never another
# Pi's values.
NODE_DOOR_PORT: Final = 4280
NODE_READER_USER: Final = "reader"
NODE_DOOR_ACCOUNT: Final = "DOOR"            # the reader's own account
NODE_DOOR_API_PREFIX: Final = "ACC.NODE.API"  # the reader's JetStream API prefix for API's imported request
# API's subject -> the reader's: one stored message at a time, nothing else.
NODE_READER_IMPORTS: Final = MappingProxyType({
    "$JS.API.STREAM.MSG.GET.*": f"{NODE_DOOR_API_PREFIX}.STREAM.MSG.GET.*",
})
NODE_READER_PUBLISH: Final = tuple(NODE_READER_IMPORTS.values())
# The Node's log (contracts/node_logs.py LOG_RECORDS_STREAM) is not for the door: a log may say more than a
# state key does, and the door asks nobody who they are (decision 0051).
NODE_READER_DENY: Final = (f"{NODE_DOOR_API_PREFIX}.STREAM.MSG.GET.RECORD_logs",)
NODE_READER_SUBSCRIBE: Final = ("_INBOX.>",)
NODE_PAGE_ACCOUNT: Final = "PAGE"            # the Pi's own page's account
NODE_PAGE_USER: Final = "page"
# What a person may press on the Pi's own page: All off, All on, Resume schedule (contracts/node_press.py).
NODE_PAGE_METHODS: Final = ("display.method.hold",)
NODE_SWITCH_ACCOUNT: Final = "SWITCH"        # the account of what switches a display for the Pi
NODE_SWITCH_USER: Final = "switch"
NODE_SWITCH_METHODS: Final = ("display.method.switch",)     # what it did (contracts/node_switch.py)
# nats-server's `allowed_connection_types` values the Node's and the hub's users are confined to: a
# user admitted on one listener cannot log in on another (the doors' permissions are the server's).
STANDARD_CONNECTION: Final = "STANDARD"        # a plain TCP client: local programs, Central inside the deployment
WEBSOCKET_CONNECTION: Final = "WEBSOCKET"      # a door's client: a Pi's reader, Home Assistant on the hub
LEAF_WEBSOCKET_CONNECTION: Final = "LEAFNODE_WS"   # a Node's leaf through Central's origin relay
LOCAL_CONNECTIONS: Final = (STANDARD_CONNECTION,)
DOOR_CONNECTIONS: Final = (WEBSOCKET_CONNECTION,)

# The page each Pi serves about itself (appliance/page, decision 0055): `http://<the Pi's address>/`.
NODE_PAGE_PORT: Final = 80

# L, the largest message (headers + payload) on either end of a leaf: node-bus.conf's max_payload AND
# the hub's (the config test binds both). A message past a Node's max_payload that reached its leaf
# would close the leaf, so the hub refuses it first, at its own client (E-W1-BUF-3).
NODE_MAX_PAYLOAD: Final = 256 * 1024
# The longest control line (a PUB's subject, reply and sizes) a client may send on either end of a
# leaf: nats-server's default (MAX_CONTROL_LINE_SIZE, ns:server/const.go:90), pinned as node-bus.conf's
# max_control_line AND the hub's (the config test binds both) so an upgrade cannot move it under the
# envelope. It is the default, so it refuses nothing the base server accepted. The server closes a
# client that sends a longer line; a leaf is exempt (it carries only what some client sent). Every
# message a Node stores came through a client on one end, so no stored subject (a KV key included)
# is longer than this (E-W1-TD-6, E-W1-TD-8).
NODE_MAX_CONTROL_LINE: Final = 4096
# What a reply naming a stored message adds besides the message: the subject, JSON-escaped at worst
# six bytes per byte (Go's encoder writes `<` as `\u003c`), plus 1 KiB for the reply's own fields.
REPLY_ENVELOPE: Final = 6 * NODE_MAX_CONTROL_LINE + 1024
# The largest message any stream, bucket or mirror stores (headers + payload; the max_msg_size every
# nodeapi builder sets): 177,408 B. A server reply about ONE stored message is at most 4/3 of it plus
# the envelope: a JSON STREAM.MSG.GET base64-encodes it and names its subject, a direct get or a
# delivery adds a few headers. (L - REPLY_ENVELOPE) * 3/4 keeps every such reply under L whatever the
# subject (E-W1-TD-2, E-W1-TD-6).
# NOT covered: a reply whose size grows with the stream's state rather than with one message. A
# STREAM.INFO asking `deleted_details` (every interior delete) or `subjects_filter` (every matching
# subject), STREAM.LIST/NAMES and CONSUMER.LIST/NAMES can pass L, and Central asking one across the
# leaf closes the leaf, again on every retry. nodeapi sends none of them (its STREAM.INFO carries no
# options); nothing stops a raw client that does (E-W1-TD-9).
MAX_STORED_MESSAGE: Final = (NODE_MAX_PAYLOAD - REPLY_ENVELOPE) * 3 // 4
# node-bus.conf's max_memory_store: the whole Node store the store lines split (the config test binds it).
NODE_STORE_BYTES: Final = 12 * 1024 * 1024

# The bus's memory fence (owner answer Q1 = start clean, E3b design §6): every Node buffer, and the
# hub's WALL, is a memory stream, so every bus start is empty and nothing a store held outlives the
# server (E-W1-CRASH-1, E-W1-FIT-2 closed). The store is heap: the bus unit (E3c) runs nats-server with
# MemoryMax = NODE_BUS_MEMORY_MAX and Environment=GOMEMLIMIT=NODE_BUS_GOMEMLIMIT. 256 MiB since the
# consumer cap (owner: RAM is not a limiting factor; erratum E-W1-CONS-2). The one place these numbers
# live: the CI fence test reads them here, and the line table (E2a) and the unit (E3c) are to read
# them here too.
NODE_BUS_MEMORY_MAX: Final = 256 * 1024 * 1024
NODE_BUS_GOMEMLIMIT: Final = 141 * 1024 * 1024   # the smallest whole MiB the fit below holds at
# What the server holds that GOMEMLIMIT does not count (thread stacks, runtime metadata, kernel
# memory charged to the cgroup): the low end of the measured 4-20 MiB.
NODE_BUS_HEADROOM: Final = 4 * 1024 * 1024
# node-bus.conf's API account `max_streams`: the server refuses an 18th stream at create (10027), never
# a write into a full one (erratum E-W1-FIT-1).
NODE_MAX_STREAMS: Final = 17
# node-bus.conf's API account `max_consumers`: the most consumers one stream holds; the server refuses
# the next at create (10026), never a write (erratum E-W1-CONS-2).
NODE_MAX_CONSUMERS: Final = 12
# Heap per stored byte at the smallest nodeapi event: the memory store keeps each message as its own
# object, so a store of small messages costs a multiple of their bytes. Measured by the fence job's
# smallest-event leg on 2.15.0 linux-arm64: 4.33 to 5.13 (erratum E-E3C-S2-1; X14: 4.7 on darwin),
# rounded up.
MEMORY_STORE_FACTOR: Final = 6
# Heap per consumer: the measured anon growth per consumer (103.5 KiB: 272 idle consumers on 17
# streams, 2.15.0 linux-arm64; rounded up; E-W1-CONS-2).
CONSUMER_HEAP: Final = 104 * 1024
# The server's idle resident memory (X14: 43.9 MiB), rounded up.
NODE_BUS_BASELINE: Final = 48 * 1024 * 1024

# The fit (E3b design §7.2), checked here at import so no build of this tree can ship a store past its
# fence: the store at the heap factor (72 MiB), plus 12 consumers on each of 17 streams (20.72 MiB),
# plus the idle server (48 MiB) is 140.72 MiB, under GOMEMLIMIT (141 MiB); GOMEMLIMIT plus the
# headroom (145 MiB) is under the fence (256 MiB). The server caps the store (max_memory_store), the
# stream count and the consumers per stream for any client, so the fit holds whatever is declared.
# The fence job measures the factor on linux-arm64 with the smallest event on every run.
if (NODE_STORE_BYTES * MEMORY_STORE_FACTOR + NODE_MAX_STREAMS * NODE_MAX_CONSUMERS * CONSUMER_HEAP
        + NODE_BUS_BASELINE > NODE_BUS_GOMEMLIMIT
        or NODE_BUS_GOMEMLIMIT + NODE_BUS_HEADROOM > NODE_BUS_MEMORY_MAX):
    raise RuntimeError("node_bus_store_past_its_fence")


# node-bus.conf's max_pending: what the server queues for one local client before it closes it as a
# slow consumer. nodeapi caps every pull at half of it (E-W1-TD-3).
NODE_MAX_PENDING: Final = 2 * 1024 * 1024

# Central's inbox namespace: Central's every hub client connects with this inbox prefix, so every
# reply to it, and only a reply to it, starts with `_CENTRAL.`.
CENTRAL_INBOX_PREFIX: Final = "_CENTRAL"
# A component's method subjects are `<component>.method.<name>` (C4): the one place Central sends a
# core request into the Node, besides the APIs below.
METHOD_TOKEN: Final = "method"

# What a Node's mirror of WALL needs from the WALL account: the consumer API it creates and deletes its
# mirror consumer through (imported under WALL_API_PREFIX), and flow control (v1 and v2 forms). The
# consumer create is a wildcard, never the literal `CREATE.WALL`: a push consumer starts delivering
# only to a subject some subscription names literally (ns:server/sublist.go:169-195), so no Node
# consumer can push its stream at the hub's import of it.
WALL_CONSUMER_SERVICES: Final = (
    "$JS.API.CONSUMER.CREATE.*",
    f"$JS.API.CONSUMER.CREATE.{WALL_STREAM}.>",
    f"$JS.API.CONSUMER.DELETE.{WALL_STREAM}.*",
)
WALL_FLOW_CONTROL_SERVICES: Final = (f"$JS.FC.{WALL_STREAM}.>", f"$JS.FC.*.*.{WALL_STREAM}.>")

# The leaf's outbound list: the only subjects a message may cross the leaf toward the hub on, the
# Node's leaf user's publish allow-list. The hub sends it to the Node in its INFO and the Node checks
# every message against it before it queues one on the leaf (ns:server/leafnode.go:1716-1735,
# client.go:3811-3818). Replies to Central, the mirror's consumer API and its flow control.
LEAF_EXPORTS: Final = (
    f"{CENTRAL_INBOX_PREFIX}.>",
    *(WALL_API_PREFIX + subject.removeprefix("$JS.API") for subject in WALL_CONSUMER_SERVICES),
    *WALL_FLOW_CONTROL_SERVICES,
)
# The leaf's inbound list: the only subjects the hub carries to the Node, the leaf user's subscribe
# allow-list and Central's publish allow-list. The Node announces a local subscription to the hub
# only inside it, so subscription churn on the Node sends the hub nothing. The Node's JetStream API,
# acknowledgements, service discovery, component methods, the mirror's deliveries and its consumer
# create replies.
LEAF_IMPORTS: Final = (
    f"$JS.{NODE_DOMAIN}.API.>",
    "$JS.ACK.>",
    "$SRV.>",
    f"*.{METHOD_TOKEN}.>",
    f"{WALL_DELIVER_PREFIX}.>",
    "$JSC.R.>",
)
# Central's subscribe allow-list: a wildcard inbox (`_CENTRAL.<id>.*`) only. A literal inbox, the only
# subject a push consumer binds to, is refused at the hub (nodeapi.pull subscribes `<inbox>.*`).
CENTRAL_SUBSCRIPTIONS: Final = (f"{CENTRAL_INBOX_PREFIX}.*.*",)

# The envelope (E3b design §7.2): the header names `nodeapi.envelope` alone builds and reads.
MESSAGE_ID_HEADER: Final = "Nats-Msg-Id"              # the server's dedupe; Central's projection dedupe
SCHEMA_MAJOR_HEADER: Final = "Photo-Wall-Schema-Major"   # Central's adapter per major (C12)
WRITER_HEADER: Final = "Photo-Wall-Writer"            # documents' writer; a method call's caller
CENTRAL_WRITER: Final = "central"                     # every Central instance writes as this


class Pipe(StrEnum):
    """The two pipes (0017 R13): each stream, line and NodeLink belongs to one."""
    FLEET = "fleet"
    SHOW = "show"


@dataclass(frozen=True)
class StoreLine:
    """A component's share of the Node store (E3b design §7.3): a byte total and a stream count. The
    split inside it ships with the component's release (`nodeapi.buffers.Slice`)."""
    name: str        # [a-z]+: the line's namespace, in each stream's metadata and subjects
    pipe: Pipe
    declarer: str    # the component whose session applies this line
    streams: int
    max_bytes: int


_KIB = 1024
STORE_LINES: Final[Mapping[str, StoreLine]] = MappingProxyType({line.name: line for line in (
    StoreLine("host", Pipe.FLEET, "host", 2, 768 * _KIB),
    StoreLine("apps", Pipe.FLEET, "apps", 3, 1536 * _KIB),
    StoreLine("display", Pipe.FLEET, "display", 3, 1536 * _KIB),
    StoreLine("logs", Pipe.FLEET, "logs", 2, 1024 * _KIB),      # contracts/node_logs.py (decision 0051)
    StoreLine("content", Pipe.SHOW, "content", 2, 1280 * _KIB),
    StoreLine("player", Pipe.SHOW, "player", 3, 4608 * _KIB),   # the Player declares its own line (0017 C4, 2026-10-16)
)})
# Every line and the WALL mirror fit the store and the server's stream count, so no line's apply is
# refused for room by another's (11 of 12 MiB, 16 of 17 streams).
if (sum(line.max_bytes for line in STORE_LINES.values()) + WALL_STREAM_BYTES > NODE_STORE_BYTES
        or sum(line.streams for line in STORE_LINES.values()) + 1 > NODE_MAX_STREAMS):
    raise RuntimeError("store_lines_past_the_store")

# The enrolment serial's charset (central/content_catalog/catalog.py). A `:` would break a leaf
# URL's user:password@ and a `.` would split $SYS.ACCOUNT.<name> subjects, so the account name
# is a hash of the serial, never the serial itself.
SERIAL_PATTERN: Final = r"[A-Za-z0-9:_.-]{1,128}"
_SERIAL = re.compile(SERIAL_PATTERN)


def account_id(serial: str) -> str:
    """The Node's hub account name: "N" plus 24 hex digits of the serial's sha256."""
    if type(serial) is not str or not _SERIAL.fullmatch(serial):
        raise ValueError("node_link_serial")
    return "N" + hashlib.sha256(serial.encode()).hexdigest()[:24]


def node_user(serial: str) -> str:
    """The Node's leaf user in its account; a selector, not a secret."""
    return "node-" + account_id(serial)


def central_user(serial: str) -> str:
    """Central's client user inside the Node's account; a selector, not a secret."""
    return "central-" + account_id(serial)



def bus_server_name(serial: str) -> str:
    """The Node bus's server name (node-bus.conf `server_name`, written by the handoff stage), which
    every client's INFO carries: a read through a Pi's door checks it before it trusts a value."""
    return node_user(serial)


NODE_NAME_CHARACTERS: Final = 6


def node_name(serial: str) -> str:
    """A Node by its serial alone: "Node " and the last NODE_NAME_CHARACTERS characters of it ("Node 28d0c1").
    Only Central's naming rule says it, for a Node nobody named that feeds no Frame (central/fleet/node_names.py);
    everything else shows the name Central serves (decision 0064). ValueError("node_link_serial")."""
    if type(serial) is not str or not _SERIAL.fullmatch(serial):
        raise ValueError("node_link_serial")
    return "Node " + serial[-NODE_NAME_CHARACTERS:]
