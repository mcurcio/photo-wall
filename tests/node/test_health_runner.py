"""The card chooser's unit (photo-wall-health.service): draining the broker and display feeds by cursor,
the root-only `status` op, the pw-display-only `overlay` op, packaging. Which card is chosen is
tests/node/health/test_cards.py's."""
import datetime
import json
import os
import socket
import stat
import sys
import threading
from pathlib import Path
from uuid import uuid4

import pytest
from node.player_statement import BrokerPages
from node.player_statement import statement as statement_document
from node.test_node_probe_broker import statement
from support.packet_pair import packet_pair
from support.repo import REPO

from appliance import feed_socket
from appliance.apps.broker_runner import feed_listener
from appliance.apps.probe import AppRunKey
from appliance.display_host import runner as display_runner
from appliance.display_host.overlay.instruction import (
    INSTRUCTION_STALE_MS,
    PresentedReport,
    encode_presented_report,
    parse_overlay_instruction,
)
from appliance.feed import Feed, answer_feed_read
from appliance.health import runner
from appliance.health.cards import CardChooser
from appliance.health.runner import (
    BrokerFeedReader,
    DisplayFeedReader,
    FeedReader,
    HealthRunner,
    HealthSocket,
    OverlayClients,
    status_document,
)
from contracts.node_faults import FAULTS, catalogue_digest

LINUX = sys.platform.startswith("linux")
KIND = socket.SOCK_SEQPACKET if LINUX else socket.SOCK_STREAM
RUN = AppRunKey(uuid4(), 101, 7, 1).document()
NEXT_RUN = AppRunKey(uuid4(), 102, 8, 2).document()


class Clock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now


def local_reader(feed):
    """The broker's feed reader whose transport is the publisher's own wire handler (no socket):
    `reader.broker` states the Player."""
    reader = BrokerFeedReader("broker", Path("/nonexistent/feed.sock"))
    reader.calls, reader.broker = 0, BrokerPages(feed)

    def read(request):
        reader.calls += 1
        return reader.broker.answer(request)

    reader._read = read
    return reader


def port(name="Virtual-1", *, connected=True, why=None, nothing=None):
    """A port's entry: a picture drawn on it, or (`nothing`) none since then and `why`."""
    drawn = connected and nothing is None and why is None
    return {"output_id": name, "connection": "connected" if connected else "disconnected",
            "picture": "drawn" if drawn else "nothing", "why_nothing": why, "due_ms": nothing, "nothing_ms": nothing}


def cards(health):
    return {name: None if card is None else (card.code, card.since) for name, card in health.chooser.cards().items()}


def local_display_reader(feed, outputs):
    """Display's feed as the controller answers it: every page carries `outputs` (B10a)."""
    reader = DisplayFeedReader("display", Path("/nonexistent/display.sock"))
    reader.feed, reader.outputs, reader.calls = feed, outputs, 0

    def read(request):
        reader.calls += 1
        return {"accepted": True, **answer_feed_read(reader.feed, request),
                "outputs": reader.outputs}

    reader._read = read
    return reader


# -- reading the feed ----------------------------------------------------------------------


def test_a_turn_drains_the_feed_while_pages_come_back_full():
    feed = Feed(512)
    for _ in range(100):
        feed.append("probe_channel", {"run": RUN, "state": "open"})
    reader = local_reader(feed)
    clock = Clock()
    HealthRunner(CardChooser(FAULTS), (reader,), clock=clock).turn()
    assert reader.cursor.after == 100 and reader.calls == 13 and reader.gaps == 0


def test_a_turn_reads_at_most_32_pages_and_resumes_next_turn():
    feed = Feed(512)
    for _ in range(300):
        feed.append("probe_channel", {"run": RUN, "state": "open"})
    reader = local_reader(feed)
    health = HealthRunner(CardChooser(FAULTS), (reader,), clock=Clock())
    health.turn()
    assert reader.cursor.after == 256 and reader.calls == 32
    health.turn()
    assert reader.cursor.after == 300 and reader.gaps == 0


def test_the_status_names_the_card_the_pages_statement_gives():
    reader, clock = local_reader(Feed(512)), Clock()
    health = HealthRunner(CardChooser(FAULTS), (reader, local_display_reader(Feed(8), [port()])), clock=clock)
    health.turn()
    assert cards(health) == {"Virtual-1": None}
    reader.broker.document = statement_document("not_responding", RUN, since=2000)
    health.turn()
    clock.now = 5000
    status = health.answer("status")
    assert status["ports"] == [{"output": "Virtual-1", "card": "app_unresponsive", "layer": "player",
                                "reason": "not_responding", "since_ms": 2000}]
    assert status["catalogue"] == catalogue_digest()


def test_a_gap_or_a_new_publisher_takes_the_pages_statement():
    """The chooser missed the facts (the ring lapped them, or the broker started again): the page says what
    the Player is in now. Mutation probe: the reader ignores the page's statement -> the first card
    stands for ever."""
    feed = Feed(4)
    reader = local_reader(feed)
    health = HealthRunner(CardChooser(FAULTS), (reader, local_display_reader(Feed(8), [port()])), clock=Clock())
    reader.broker.state("not_responding", RUN)
    health.turn()
    assert cards(health) == {"Virtual-1": ("app_unresponsive", None)}
    for state, run, code in (("not_responding", RUN, "app_unresponsive"), ("stopped", NEXT_RUN, "app_absent")):
        reader.broker.state(state, run)
        for _ in range(10):                                    # laps the 4-event ring
            feed.append("probe_channel", {"run": RUN, "state": "open"})
        health.turn()
        assert cards(health) == {"Virtual-1": (code, None)}
    assert reader.gaps == 2
    reader.broker = BrokerPages(Feed(8))                       # the broker restarted: a new incarnation
    reader.broker.state("cant_tell", NEXT_RUN)
    health.turn()
    assert cards(health) == {"Virtual-1": None} and reader.cursor.incarnation == reader.broker.feed.incarnation


def test_a_page_without_a_statement_is_a_counted_failure():
    reader = local_reader(Feed(8))
    reader.broker.document = {"state": "asleep"}
    HealthRunner(CardChooser(FAULTS), (reader,), clock=Clock()).turn()
    assert reader.failures == 1 and reader.document()["last_failure"] == "player_stated"


@pytest.mark.parametrize("failure", [FileNotFoundError(), TimeoutError(),
                                     ValueError("feed_read_refused")])
def test_an_unreadable_feed_leaves_the_cards_and_cursor_as_they_were(failure):
    reader = local_reader(Feed(8))
    health = HealthRunner(CardChooser(FAULTS), (local_display_reader(Feed(8), [port()]), reader), clock=Clock())
    reader.broker.state("not_responding", RUN)
    health.turn()
    before = cards(health)

    def broken(request):
        raise failure

    reader._read = broken
    health.turn()
    assert cards(health) == before == {"Virtual-1": ("app_unresponsive", None)}
    assert reader.failures == 1 and reader.document()["last_failure"]


def test_a_malformed_page_is_a_failure_not_a_crash():
    reader = local_reader(Feed(8))
    reader._read = lambda request: {**reader.broker.answer(request), "events": "x"}
    HealthRunner(CardChooser(FAULTS), (reader,), clock=Clock()).turn()
    assert reader.failures == 1 and reader.document()["last_failure"] == "feed_page"


def test_the_reader_drains_the_brokers_real_feed_socket(tmp_path):
    """End to end over the broker's own feed socket (the chooser as uid pw-health)."""
    directory = tmp_path / "app-feed"
    directory.mkdir(mode=0o750)
    feed = Feed(512)
    for _ in range(20):
        feed.append("probe_channel", {"run": RUN, "state": "open"})
    player = statement()
    listener = feed_listener(feed, player, directory / "feed.sock", owner_uid=os.getuid(),
                             group=os.getgid(),
                             peer=lambda connection: 10006, kind=KIND)
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            listener.serve()
            stop.wait(0.005)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        reader = BrokerFeedReader("broker", listener.path, kind=KIND)
        HealthRunner(CardChooser(FAULTS), (reader,), clock=Clock()).turn()
    finally:
        stop.set()
        thread.join()
        listener.close()
    assert reader.cursor.after == 20 and reader.reads == 3 and reader.failures == 0
    assert reader.cursor.incarnation == feed.incarnation


def test_an_absent_broker_is_a_counted_failure(tmp_path):
    reader = FeedReader("broker", tmp_path / "missing.sock", kind=KIND)
    HealthRunner(CardChooser(FAULTS), (reader,), clock=Clock()).turn()
    assert reader.failures == 1 and reader.reads == 0


# -- health.sock ---------------------------------------------------------------------------


@pytest.fixture
def server(tmp_path):
    directory = tmp_path / "health"
    directory.mkdir(mode=0o755)
    peers = {"uid": 0}
    health = HealthRunner(CardChooser(FAULTS), (local_reader(Feed(8)),), clock=Clock())
    served = HealthSocket(directory / "health.sock", health.answer, stream=health.stream,
                          peer=lambda connection: peers["uid"], kind=KIND)
    yield served, peers, health
    health.overlay.close()
    served.close()


def ask(served, request, *, refused=False):
    client = socket.socket(socket.AF_UNIX, served.listener.type)
    client.settimeout(2)
    try:
        client.connect(str(served.path))
        client.sendall(request)
        served.serve()
        try:
            raw = client.recv(1 << 20)
        except ConnectionResetError:
            if not refused:
                raise
            raw = b""
    finally:
        client.close()
    return json.loads(raw) if raw else None


def test_the_health_socket_is_world_connectable(server):
    served, _, _ = server
    info = served.path.lstat()
    assert stat.S_ISSOCK(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o666


def test_root_reads_the_status(server):
    served, _, health = server
    status = ask(served, b'{"op":"status"}')
    assert status["accepted"] is True
    assert set(status) == {"accepted", "ports", "overlay", "presented", "catalogue", "feeds"}
    assert status["ports"] == status["presented"] == []
    assert status["overlay"] == {"instructions": [], "clients": 0}
    assert set(status["feeds"]) == {"broker"}
    assert status == {"accepted": True, **status_document(health.chooser, health.readers, 0)}


@pytest.mark.parametrize("uid", [10006, 10005, 10004, 10003, 65534])
def test_status_is_for_root_only(server, uid):
    served, peers, _ = server
    peers["uid"] = uid
    assert ask(served, b'{"op":"status"}', refused=True) is None


@pytest.mark.parametrize("request_bytes", [b'{"op":"status","x":1}', b"[]", b"not json",
                                           b'{"op":"events","after":0}', b'{"op":"overlay","x":1}'])
def test_a_bad_request_from_root_is_refused_without_detail(server, request_bytes):
    served, _, _ = server
    assert ask(served, request_bytes) == {"accepted": False, "reason": "health_request"}


def test_overlay_is_not_roots(server):
    served, _, health = server
    assert ask(served, b'{"op":"overlay"}', refused=True) is None
    assert health.overlay.connections == []


def test_without_a_stream_handler_overlay_is_refused(tmp_path):
    directory = tmp_path / "health"
    directory.mkdir(mode=0o755)
    served = HealthSocket(directory / "health.sock", lambda operation: {},
                          peer=lambda connection: runner.PW_DISPLAY_UID, kind=KIND)
    try:
        assert ask(served, b'{"op":"overlay"}') == {"accepted": False, "reason": "health_request"}
    finally:
        served.close()


def test_serving_never_waits_for_an_absent_client(server):
    served, _, _ = server
    served.serve()  # nothing pending: returns at once (non-blocking accept)


def test_a_stale_socket_is_replaced_but_a_foreign_file_or_open_directory_is_not(tmp_path):
    directory = tmp_path / "health"
    directory.mkdir(mode=0o755)
    first = HealthSocket(directory / "health.sock", lambda operation: {}, kind=KIND)
    first.listener.close()  # crashed: the socket file stays behind
    HealthSocket(directory / "health.sock", lambda operation: {}, kind=KIND).close()
    (directory / "health.sock").write_text("not a socket")
    with pytest.raises(ValueError, match="^health_socket_ownership$"):
        HealthSocket(directory / "health.sock", lambda operation: {}, kind=KIND)
    directory.chmod(0o775)
    with pytest.raises(ValueError, match="^health_directory$"):
        HealthSocket(directory / "health.sock", lambda operation: {}, kind=KIND)


def test_health_sock_reads_peers_with_the_kernel_peer_uid():
    # One SO_PEERCRED reading for every node socket (tests/test_feed_socket.py), never a copy.
    assert runner.peer_uid is feed_socket.peer_uid
    assert HealthSocket.__init__.__kwdefaults__["peer"] is feed_socket.peer_uid


# -- packaging -----------------------------------------------------------------------------


def test_the_choosers_closure_is_small_and_the_base_ships_its_unit():
    from node.launcher_closures import closure

    modules = set(closure("health-judge").modules)
    assert {"appliance.health.runner", "appliance.health.cards", "contracts.node_faults", "contracts.fault_order",
            "appliance.kernel", "appliance.display_host.overlay.instruction"} <= modules
    # The chooser pulls in no broker, no compositor and no bus code.
    assert not [module for module in modules if module.startswith((
        "appliance.apps.broker", "appliance.apps.probe_channel",
        "appliance.display_host.weston", "appliance.display_host.runner", "nodeapi", "nats"))]
    assert (REPO / "appliance/launchers/health-judge/__main__.py").is_file()
    unit = (REPO / "appliance/systemd/photo-wall-health.service").read_text().splitlines()
    for line in ("User=pw-health", "Group=pw-health", "SupplementaryGroups=pw-node-feeds",
                 "RuntimeDirectory=photo-wall-health", "RuntimeDirectoryMode=0755",
                 "RestrictAddressFamilies=AF_UNIX", "ProtectSystem=strict", "PrivateDevices=yes",
                 "NoNewPrivileges=yes", "CapabilityBoundingSet=", "MemoryMax=64M",
                 "Restart=always", "RestartSec=2", "Slice=photowallbase.slice",
                 "After=photo-wall-app-broker.service",
                 "ExecStart=/usr/bin/python3 -I -B /usr/lib/photo-wall/node/health-judge"):
        assert line in unit, line
    target = (REPO / "appliance/systemd/photo-wall-node.target").read_text()
    wants = next(line for line in target.splitlines() if line.startswith("Wants="))
    assert "photo-wall-health.service" in wants.split("=", 1)[1].split()
    assert runner.HEALTH_SOCKET.parent.name == "photo-wall-health"


# -- the display feed ----------------------------------------------------------------------


def test_the_chooser_reads_displays_feed_at_displays_path():
    # The chooser's closure may not import the controller, so the path is named twice and pinned.
    assert runner.DISPLAY_FEED_SOCKET == display_runner.FEED_SOCKET


def test_a_chooser_started_after_the_display_ring_lapped_still_has_every_port():
    """~32 presentations/s lap the 256 ring in ~8 s (E-AP1-1): every page carries every port."""
    feed = Feed(4)
    for index in range(50):
        feed.append("CompositorPresentation", {"index": index})
    ports = [port(), port("HDMI-A-2", why="no_frame_placed", nothing=0), port("HDMI-A-1", connected=False)]
    for _restart in range(2):  # started after the lap, then restarted (a fresh chooser and cursor)
        display = local_display_reader(feed, ports)
        health = HealthRunner(CardChooser(FAULTS), (display,), clock=Clock())
        health.turn()
        assert display.gaps == 1 and display.failures == 0
        assert cards(health) == {"HDMI-A-2": ("no_frame_placed", 0), "Virtual-1": None}
        assert [(i["output"], i["tint"]) for i in health.answer("status")["overlay"]["instructions"]] == [
            ("HDMI-A-2", True), ("Virtual-1", False)]


def test_a_malformed_snapshot_is_a_counted_failure_and_the_cursor_stays():
    feed = Feed(8)
    feed.append("CompositorPresentation", {"index": 0})
    display = local_display_reader(feed, [{"output_id": "Virtual-1"}])
    health = HealthRunner(CardChooser(FAULTS), (display,), clock=Clock())
    health.turn()
    assert display.failures == 1 and display.last_failure == "display_snapshot"
    assert display.cursor.after == 0 and cards(health) == {}
    display.outputs = [port()]
    health.turn()
    assert display.cursor.after == 1 and display.failures == 1 and cards(health) == {"Virtual-1": None}


def test_the_reader_drains_the_display_controllers_real_feed_socket(tmp_path):
    """End to end over Display's own feed socket (the chooser as uid pw-health)."""
    from node.display.test_node_display_runner import FakeBackend, Layers

    controller = display_runner.Controller(FakeBackend(), layers=Layers())
    for index in range(20):
        controller.feed.append("Observed", {"index": index})
    directory = tmp_path / "display-feed"
    directory.mkdir(mode=0o750)
    listener = display_runner.feed_listener(controller, directory / "feed.sock",
                                            group=os.getgid(), peer=lambda connection: 10006,
                                            kind=KIND)
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            listener.serve()
            stop.wait(0.005)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        reader = DisplayFeedReader("display", listener.path, kind=KIND)
        health = HealthRunner(CardChooser(FAULTS), (reader,), clock=Clock())
        health.turn()
    finally:
        stop.set()
        thread.join()
        listener.close()
    assert reader.cursor.after == 20 and reader.failures == 0
    assert cards(health) == {"Virtual-1": ("no_frame_placed", 2**40)}


# -- the overlay op ------------------------------------------------------------------------

def chosen(outputs=None, *, clock=None):
    clock = clock or Clock()
    display = local_display_reader(Feed(8), outputs or [port()])
    broker = local_reader(Feed(64))
    # The Pi's wall clock reads the boot clock plus 07:17 UTC on 2026-10-20 (the card's time).
    card = runner.CardClock(wall=lambda: WALL_AT_0 + clock.now, zone=lambda: datetime.UTC)
    health = HealthRunner(CardChooser(FAULTS), (broker, display), clock=clock, card=card)
    health.turn()
    return health, broker, display, clock


WALL_AT_0 = int(datetime.datetime(2026, 10, 20, 7, 17, tzinfo=datetime.UTC).timestamp() * 1000)


def received(connection):
    packets = []
    connection.setblocking(False)
    while True:
        try:
            packets.append(parse_overlay_instruction(connection.recv(4096)))
        except BlockingIOError:
            return packets


@pytest.fixture
def pairs():
    made = []

    def make():
        ours, theirs = packet_pair()
        made.append(theirs)
        return ours, theirs

    yield make
    for connection in made:
        connection.close()


def test_a_client_gets_every_ports_instruction_when_it_connects(pairs):
    health, *_ = chosen([port(), port("HDMI-A-2")])
    ours, theirs = pairs()
    health.stream("overlay", ours)
    assert [(i.output, i.tint, i.lines) for i in received(theirs)] == [
        ("HDMI-A-2", False, ("", "")), ("Virtual-1", False, ("", ""))]
    health.overlay.close()


def test_changes_are_pushed_each_turn_and_everything_every_v_over_3(pairs):
    health, broker, _display, clock = chosen()
    ours, theirs = pairs()
    health.stream("overlay", ours)
    [first] = received(theirs)  # chosen()'s turn already refreshed at 0
    health.turn()
    assert received(theirs) == []
    clock.now = 1000
    health.turn()
    assert received(theirs) == []  # nothing changed, refresh not due
    broker.broker.state("not_responding", RUN)
    clock.now = 6000  # a refresh is also due here, so it counts from now
    health.turn()
    [tinted] = received(theirs)
    assert tinted.tint and tinted.serial > first.serial
    # Stated at 6000 ms on the boot clock: 07:17:06 on the Pi's own clock.
    assert tinted.lines[0] == FAULTS["app_unresponsive"].household_line + " · since 07:17"
    clock.now = 7000  # a change between refreshes is pushed on its own turn
    broker.broker.state("starting_up", NEXT_RUN)
    health.turn()  # another run starts: the card clears
    [cleared] = received(theirs)
    assert cleared.serial > tinted.serial and not cleared.tint
    tinted = cleared
    clock.now = 6000 + INSTRUCTION_STALE_MS // 3 - 1
    health.turn()
    assert received(theirs) == []
    clock.now = 6000 + INSTRUCTION_STALE_MS // 3
    health.turn()
    assert received(theirs) == [tinted]  # re-pushed unchanged (same serial)
    health.overlay.close()


def test_a_reconnected_client_is_re_pushed_everything(pairs):
    health, _broker, _display, clock = chosen()
    first, theirs = pairs()
    health.stream("overlay", first)
    pushed = received(theirs)
    theirs.close()
    clock.now = INSTRUCTION_STALE_MS // 3
    health.turn()  # the refresh cannot reach the closed client: dropped
    assert health.overlay.connections == []
    again, theirs = pairs()
    health.stream("overlay", again)
    assert received(theirs) == pushed
    health.overlay.close()


def test_presented_reports_are_kept_in_the_status(pairs):
    health, *_ = chosen()
    ours, theirs = pairs()
    health.stream("overlay", ours)
    [instruction] = received(theirs)
    theirs.send(encode_presented_report(PresentedReport("Virtual-1", instruction.serial)))
    health.overlay.receive(ours, 0)
    status = health.answer("status")
    assert status["presented"] == [{"output": "Virtual-1", "serial": instruction.serial, "age_ms": 0}]
    assert status["overlay"]["clients"] == 1
    health.overlay.close()


@pytest.mark.parametrize("packet", [b"", b"not json", b'{"output":"Virtual-1"}', b"x" * 600])
def test_a_client_sending_anything_but_a_report_is_dropped(pairs, packet):
    health, *_ = chosen()
    ours, theirs = pairs()
    health.stream("overlay", ours)
    if packet:
        theirs.send(packet)
    else:
        theirs.close()  # EOF
    health.overlay.receive(ours, 0)
    assert health.overlay.connections == []
    assert health.answer("status")["presented"] == []


def test_a_fifth_client_replaces_the_oldest(pairs):
    health, *_ = chosen()
    connections = [pairs()[0] for _ in range(runner.MAX_OVERLAY_CLIENTS + 1)]
    for connection in connections:
        health.stream("overlay", connection)
    assert health.overlay.connections == connections[1:]
    assert connections[0].fileno() == -1
    health.overlay.close()


def test_overlay_clients_unregister_from_the_selector_when_dropped(pairs):
    import selectors

    health, *_ = chosen()
    with selectors.DefaultSelector() as selector:
        health.overlay.attach(selector)
        ours, theirs = pairs()
        health.stream("overlay", ours)
        assert selector.get_key(ours).data == "overlay"
        theirs.close()
        health.overlay.receive(ours, 0)
        assert len(selector.get_map()) == 0
    assert isinstance(health.overlay, OverlayClients)


@pytest.mark.parametrize("uid", [0, 10004, 10006, 65534])
def test_only_pw_display_opens_overlay(server, uid):
    served, peers, health = server
    peers["uid"] = uid
    assert ask(served, b'{"op":"overlay"}', refused=True) is None
    assert health.overlay.connections == []


def test_pw_display_opens_overlay_and_the_connection_stays_open(server):
    served, peers, health = server
    peers["uid"] = runner.PW_DISPLAY_UID
    display = local_display_reader(Feed(8), [port()])
    health.readers = (*health.readers, display)
    health.turn()
    client = socket.socket(socket.AF_UNIX, served.listener.type)
    client.settimeout(2)
    try:
        client.connect(str(served.path))
        client.sendall(b'{"op":"overlay"}')
        served.serve()
        instruction = parse_overlay_instruction(client.recv(4096))
        assert (instruction.output, instruction.tint) == ("Virtual-1", False)
        assert len(health.overlay.connections) == 1
        assert ask(served, b'{"op":"status"}', refused=True) is None  # pw-display: no status
    finally:
        client.close()

