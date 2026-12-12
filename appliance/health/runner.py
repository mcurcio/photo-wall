"""The card chooser's unit (`photo-wall-health.service`, uid pw-health): what the Player and the HDMI
ports state on this Node in, the card on each port's screen out.

Every 500 ms it drains two node feeds by cursor, one request per connection, repeating while a
page comes back full (at most 32 reads per feed a turn): the app broker's
(`/run/photo-wall-app-feed/feed.sock`), whose every page carries the Player's statement whole, and the
display controller's (`/run/photo-wall-display-feed/feed.sock`), whose every page carries the ports'.
Each page's statement replaces the one held, so a gap, or a program that starts again, loses nothing.
An unreadable feed (including Display's `response_bound`) leaves the cards as they were and is counted.

It serves `/run/photo-wall-health/health.sock` (socket 0666, the operation chosen by the first
packet and admitted per `SO_PEERCRED` uid): `status` (uid 0 only) answers each port's card, the overlay
instructions and each feed's read position, then closes; `overlay` (uid 10005, pw-display's overlay
client, only) stays open: each connected port's `OverlayInstruction` (one packet each) is pushed
at once, whenever one changes, and every V/3, and `PresentedReport` packets are read back. It never
connects to the compositor, the bus or Central, and never launches or kills anything (its unit allows
AF_UNIX alone).

The rules are appliance/health/cards.py's over contracts/fault_order.py, the lines
`contracts.node_faults`'. Each card's time is the Pi's own wall clock in its local zone, read with the
boot clock whenever instructions are projected.
"""

from __future__ import annotations

import datetime
import json
import os
import selectors
import socket
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from appliance.display_host.overlay.instruction import (
    INSTRUCTION_STALE_MS,
    OverlayInstruction,
    encode_overlay_instruction,
    parse_presented_report,
)
from appliance.feed import READ_LIMIT, FeedCursor
from appliance.feed_socket import peer_uid
from appliance.health.cards import CardChooser, port_words
from appliance.kernel.app_facts import PLAYER_STATED, player_stated
from appliance.kernel.clock import boottime_ms, wall_ms
from contracts.node_faults import FAULTS, catalogue_digest
from contracts.strict_json import loads_object

BROKER_FEED_SOCKET = Path("/run/photo-wall-app-feed/feed.sock")
# Display's feed socket for node readers (appliance/display_host/runner.py FEED_SOCKET; the
# chooser's closure must not import the controller, so the path is named here and pinned by a test).
DISPLAY_FEED_SOCKET = Path("/run/photo-wall-display-feed/feed.sock")
HEALTH_SOCKET = Path("/run/photo-wall-health/health.sock")
READ_PERIOD_SECONDS = 0.5
DRAIN_READS = 32  # pages per feed per turn
FEED_REPLY_WAIT_SECONDS = 1.0  # the broker answers on its main loop: give up this turn, not the feed
MAX_FEED_REPLY = 65536
MAX_REQUEST = 4096
REQUEST_WAIT_SECONDS = 0.05
REQUESTS_PER_TURN = 8
PW_DISPLAY_UID = 10005  # Weston and the overlay client it spawns
# Each operation and the peer uids admitted to it.
OPERATIONS: Mapping[str, frozenset[int]] = {"status": frozenset({0}),
                                            "overlay": frozenset({PW_DISPLAY_UID})}
STREAMS = frozenset({"overlay"})  # operations whose connection stays open
OVERLAY_REFRESH_MS = INSTRUCTION_STALE_MS // 3  # every instruction re-pushed this often (V/3)
MAX_OVERLAY_CLIENTS = 4  # a fifth connection replaces the oldest (a respawned client)
MAX_REPORT = 512
REPORTS_PER_WAKE = 16
SEQPACKET = socket.SOCK_SEQPACKET


def local_zone() -> datetime.tzinfo:
    """The Pi's local zone now (read each time, so a daylight-saving change is followed)."""
    return datetime.datetime.now().astimezone().tzinfo


class CardClock:
    """The wall clock and local zone a card's time is read in (`wall_ms`, `local_zone`)."""

    def __init__(self, wall=wall_ms, zone=local_zone):
        self.wall, self.zone = wall, zone

    def instructions(self, chooser: CardChooser, now_ms: int) -> tuple[OverlayInstruction, ...]:
        return chooser.instructions(now_ms, wall_ms=self.wall(), zone=self.zone())


class FeedReader:
    """One publisher's feed, read by cursor (the publisher answers one request per accept)."""

    def __init__(self, name: str, path: Path, *, kind: int = SEQPACKET,
                 wait: float = FEED_REPLY_WAIT_SECONDS):
        self.name, self.path, self.kind, self.wait = name, path, kind, wait
        self.cursor = FeedCursor()
        self.reads = self.gaps = self.failures = 0
        self.last_failure: str | None = None

    def drain(self, chooser: CardChooser) -> None:
        for _ in range(DRAIN_READS):
            try:
                page = self._read(self.cursor.request())
                self._check(page)
                events, resnapshot = self.cursor.advance(page)
            except (OSError, ValueError) as error:
                # Unreadable this turn: the cards stand, the next turn asks again.
                self.failures += 1
                self.last_failure = str(error) if isinstance(error, ValueError) else type(error).__name__
                return
            self.reads += 1
            if resnapshot:
                self.gaps += 1
            self._take(chooser, page)
            if len(events) < READ_LIMIT:
                return

    def _check(self, page: dict) -> None:
        """Refuse a page before the cursor moves."""

    def _take(self, chooser: CardChooser, page: dict) -> None:
        """The page's statement, to the chooser."""
        raise NotImplementedError

    def _read(self, request: dict) -> dict:
        with socket.socket(socket.AF_UNIX, self.kind) as connection:
            connection.settimeout(self.wait)
            connection.connect(str(self.path))
            connection.sendall(json.dumps(request, separators=(",", ":")).encode())
            raw = connection.recv(MAX_FEED_REPLY + 1)
        reply = loads_object(raw, max_bytes=MAX_FEED_REPLY)
        if reply is None or reply.get("accepted") is not True:
            raise ValueError("feed_read_refused")
        return reply

    def document(self) -> dict:
        incarnation = self.cursor.incarnation
        return {"socket": str(self.path), "after": self.cursor.after,
                "publisher_incarnation": None if incarnation is None else str(incarnation),
                "reads": self.reads, "gaps": self.gaps, "failures": self.failures,
                "last_failure": self.last_failure}


class BrokerFeedReader(FeedReader):
    """The broker's feed, for the Player's statement every page carries whole (PLAYER_STATED, current
    at the reply). It is never a one-time event, so a chooser or broker that starts again loses
    nothing, the time the Player died or froze included (issue #137; `appliance.kernel.app_facts`)."""

    def _check(self, page: dict) -> None:
        player_stated(page.get(PLAYER_STATED))

    def _take(self, chooser: CardChooser, page: dict) -> None:
        chooser.player(player_stated(page[PLAYER_STATED]))


class DisplayFeedReader(FeedReader):
    """The display controller's feed, for the ports' statements every page carries whole (`outputs`,
    current at the reply)."""

    def _check(self, page: dict) -> None:
        port_words(page.get("outputs"))

    def _take(self, chooser: CardChooser, page: dict) -> None:
        chooser.ports(page["outputs"])


def _instruction_document(instruction: OverlayInstruction) -> dict:
    return {"output": instruction.output, "serial": instruction.serial, "tint": instruction.tint,
            "lines": list(instruction.lines)}


def status_document(chooser: CardChooser, readers: Sequence[FeedReader], now_ms: int, *,
                    overlay_clients: int = 0, card: CardClock | None = None) -> dict:
    """The `status` answer: each connected port's card, the overlay instructions, what the overlay
    client presented and the feed positions."""
    card = card or CardClock()
    instructions = card.instructions(chooser, now_ms)
    return {**chooser.status(now_ms),
            "overlay": {"instructions": [_instruction_document(instruction) for instruction in instructions],
                        "clients": overlay_clients},
            "catalogue": catalogue_digest(),
            "feeds": {reader.name: reader.document() for reader in readers}}


class OverlayClients:
    """The open `overlay` connections. Each gets every connected port's instruction when it
    connects, then the changed ones each turn and all of them every V/3; it sends back
    `PresentedReport`s. A connection that cannot take a packet at once, sends a malformed one or
    closes is dropped (the client reconnects and is re-pushed everything)."""

    def __init__(self, chooser: CardChooser, *, limit: int = MAX_OVERLAY_CLIENTS,
                 refresh_ms: int = OVERLAY_REFRESH_MS, card: CardClock | None = None):
        self.chooser, self.limit, self.refresh_ms = chooser, limit, refresh_ms
        self.card = card or CardClock()
        self.connections: list[socket.socket] = []
        self.selector: selectors.BaseSelector | None = None
        self._sent: dict[str, OverlayInstruction] = {}
        self._refreshed_ms: int | None = None

    def attach(self, selector: selectors.BaseSelector) -> None:
        self.selector = selector
        for connection in self.connections:
            selector.register(connection, selectors.EVENT_READ, "overlay")

    def adopt(self, connection: socket.socket, now_ms: int) -> None:
        connection.setblocking(False)
        while len(self.connections) >= self.limit:
            self.drop(self.connections[0])
        self.connections.append(connection)
        if self.selector is not None:
            self.selector.register(connection, selectors.EVENT_READ, "overlay")
        for instruction in self.card.instructions(self.chooser, now_ms):
            if not self._send(connection, instruction):
                return

    def publish(self, now_ms: int) -> None:
        current = self.card.instructions(self.chooser, now_ms)
        refresh = self._refreshed_ms is None or now_ms - self._refreshed_ms >= self.refresh_ms
        due = [instruction for instruction in current
               if refresh or self._sent.get(instruction.output) != instruction]
        self._sent = {instruction.output: instruction for instruction in current}
        if refresh:
            self._refreshed_ms = now_ms
        for connection in list(self.connections):
            for instruction in due:
                if not self._send(connection, instruction):
                    break

    def receive(self, connection: socket.socket, now_ms: int) -> None:
        for _ in range(REPORTS_PER_WAKE):
            try:
                raw = connection.recv(MAX_REPORT + 1)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                self.drop(connection)
                return
            try:
                if not raw or len(raw) > MAX_REPORT:
                    raise ValueError("presented_report")
                report = parse_presented_report(raw)
            except ValueError:
                self.drop(connection)  # closed, or not Display's report language
                return
            self.chooser.presented(report, now_ms)

    def drop(self, connection: socket.socket) -> None:
        if connection in self.connections:
            self.connections.remove(connection)
            if self.selector is not None:
                self.selector.unregister(connection)
        connection.close()

    def close(self) -> None:
        for connection in list(self.connections):
            self.drop(connection)

    def _send(self, connection: socket.socket, instruction: OverlayInstruction) -> bool:
        try:
            connection.send(encode_overlay_instruction(instruction))
            return True
        except OSError:  # full (EAGAIN) or gone: the client reconnects
            self.drop(connection)
            return False


class HealthSocket:
    """`health.sock`: one request per accept, the operation admitted per peer uid.

    A peer admitted to no operation is closed unread with no reply; an admitted peer naming an
    operation it is not admitted to is closed with no reply; a malformed request from an
    admitted peer gets `health_request`. An admitted `overlay` request gets no reply: its
    connection is handed to `stream` and stays open."""

    def __init__(self, path: Path, answer: Callable[[str], dict], *,
                 stream: Callable[[str, socket.socket], None] | None = None,
                 operations: Mapping[str, frozenset[int]] = OPERATIONS, peer=peer_uid,
                 kind: int = SEQPACKET, owner_uid: int | None = None):
        self.path, self.answer, self.operations, self.peer = path, answer, operations, peer
        self.stream = stream  # takes an admitted STREAMS connection (it stays open)
        self.owner_uid = os.geteuid() if owner_uid is None else owner_uid
        self.peers = frozenset().union(*operations.values())
        directory = path.parent.lstat()
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != self.owner_uid
                or directory.st_mode & 0o022):
            raise ValueError("health_directory")
        self._remove_stale()
        self.listener = socket.socket(socket.AF_UNIX, kind)
        try:
            self.listener.bind(str(path))
            os.chmod(path, 0o666)  # any local peer may connect; each operation checks the uid
            info = path.lstat()
            self.identity = info.st_dev, info.st_ino
            self.listener.listen(8)
            self.listener.setblocking(False)
        except BaseException:
            self.listener.close()
            raise

    def _remove_stale(self) -> None:
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != self.owner_uid:
            raise ValueError("health_socket_ownership")
        self.path.unlink()

    def serve(self, budget: int = REQUESTS_PER_TURN) -> None:
        for _ in range(budget):
            try:
                connection, _ = self.listener.accept()
            except (BlockingIOError, InterruptedError):
                return
            if not self._serve_one(connection):
                connection.close()

    def _serve_one(self, connection: socket.socket) -> bool:
        """Answer one accepted connection; True iff it was handed on (and stays open)."""
        try:
            uid = self.peer(connection)
            if uid not in self.peers:
                return False  # admitted to nothing: closed unread
            connection.settimeout(REQUEST_WAIT_SECONDS)
            raw = connection.recv(MAX_REQUEST + 1)
        except OSError:
            return False
        request = loads_object(raw, max_bytes=MAX_REQUEST)
        operation = request.get("op") if request is not None and set(request) == {"op"} else None
        if operation not in self.operations or (operation in STREAMS and self.stream is None):
            reply = {"accepted": False, "reason": "health_request"}
        elif uid not in self.operations[operation]:
            return False  # not admitted to this operation: no reply
        elif operation in STREAMS:
            self.stream(operation, connection)
            return True
        else:
            reply = {"accepted": True, **self.answer(operation)}
        try:
            connection.sendall(json.dumps(reply, separators=(",", ":")).encode())
        except OSError:
            pass
        return False

    def close(self) -> None:
        self.listener.close()
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return
        if (info.st_dev, info.st_ino) == self.identity:
            self.path.unlink()


class HealthRunner:
    """One chooser, its feed readers, its socket and the overlay clients on one thread: reads
    and publishes every READ_PERIOD, answers requests and reads reports in between."""

    def __init__(self, chooser: CardChooser, readers: Sequence[FeedReader], *,
                 clock: Callable[[], int] = boottime_ms, card: CardClock | None = None):
        self.chooser, self.readers, self.clock = chooser, tuple(readers), clock
        self.card = card or CardClock()
        self.overlay = OverlayClients(chooser, card=self.card)

    def turn(self) -> None:
        for reader in self.readers:
            reader.drain(self.chooser)
        self.overlay.publish(self.clock())

    def answer(self, operation: str) -> dict:
        if operation != "status":
            raise ValueError("health_request")
        return status_document(self.chooser, self.readers, self.clock(),
                               overlay_clients=len(self.overlay.connections), card=self.card)

    def stream(self, operation: str, connection: socket.socket) -> None:
        if operation != "overlay":
            raise ValueError("health_request")
        self.overlay.adopt(connection, self.clock())

    def run(self, server: HealthSocket, *, period: float = READ_PERIOD_SECONDS) -> None:
        with selectors.DefaultSelector() as selector:
            selector.register(server.listener, selectors.EVENT_READ, "listener")
            self.overlay.attach(selector)
            due = time.monotonic()
            while True:
                if time.monotonic() >= due:
                    self.turn()
                    due = time.monotonic() + period
                for key, _mask in selector.select(timeout=max(0.0, due - time.monotonic())):
                    if key.data == "listener":
                        server.serve()
                    else:
                        self.overlay.receive(key.fileobj, self.clock())


def main() -> None:
    runner = HealthRunner(CardChooser(FAULTS), (BrokerFeedReader("broker", BROKER_FEED_SOCKET),
                                                DisplayFeedReader("display", DISPLAY_FEED_SOCKET)))
    server = HealthSocket(HEALTH_SOCKET, runner.answer, stream=runner.stream)
    try:
        runner.run(server)
    finally:
        runner.overlay.close()
        server.close()


if __name__ == "__main__":
    main()
