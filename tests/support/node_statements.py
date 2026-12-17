"""What a Node states on its bus, as Central hears it: committed by Central's real link store as the
worker's fleet-pipe NodeLink drains it (its judges run), and held in the copy Central's readers read
when no process set its own (`central_mirror`, decision 0042): the Node, its Player, each HDMI port,
its Display and the Player's Frame reports (contracts/node_state.py, node_player.py, node_ports.py).
One home for the tests and the browser's house (tests/browser/home_house.py). Each test starts with an
empty copy (tests/conftest.py)."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import count
from types import MappingProxyType
from typing import Any, Final

from central.content_catalog.catalog import device_id_for_serial
from central.db import DatabaseTransactionClock
from central.fleet.node_bus_presence import record_hub_reachable_in, record_presence_in
from central.fleet.node_observations import NodeObservations
from central.infra.node_link_latest import read_by_default
from central.infra.node_link_store import PgLinkStores
from central.infra.node_state_mirror import NodeStateMirror
from central.scheduler import JobName, SchedulerFacts, SchedulerStatus, StepHealth
from contracts.layers import (
    DisplayWord,
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortConnection,
    PortPicture,
    PortReason,
)
from contracts.node_link import STORE_LINES, Pipe
from contracts.node_output import DisplayIdentity
from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY, PlayerState, encode_player_state
from contracts.node_ports import (
    DisplayState,
    PortState,
    display_state_key,
    encode_display_state,
    encode_port_state,
    port_state_key,
)
from contracts.node_state import (
    FRAMES_KEY,
    HOST_LINE,
    HOST_NODE_KEY,
    PLAYER_LINE,
    FrameNotDrawn,
    FrameReport,
    FrameReports,
    NodeState,
    encode_frame_reports,
    encode_node_state,
)
from nodeapi.buffers import state_prefix, state_stream
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read

BOOT: Final = "11111111-2222-3333-4444-555555555555"
RUN: Final = f"{BOOT}.1"
SINCE: Final = "2026-11-22T08:10:00Z"     # a set time of the Node's clock
PORT: Final = "HDMI-A-1"
MNN: Final = DisplayIdentity(maker="XYM", product=5475, name="MNN", serial="42")
EPOCH: Final = "epoch"
_SEQUENCE = count(1)


def _in_a_thread(work: Any) -> None:
    """Its own thread, so a caller already inside an event loop (Playwright's) can call it."""
    with ThreadPoolExecutor(1) as worker:
        worker.submit(asyncio.run, work).result()


class _HeardClock:
    """The wall clock, but `ago` seconds earlier while a test says so (`heard_ago`)."""

    def __init__(self) -> None:
        self.ago = 0.0

    def utc(self) -> float:
        return time.time() - self.ago

    def monotonic(self) -> float:
        return time.monotonic()


_HEARD_AT = _HeardClock()
_COPY: list[tuple[NodeStateMirror, Callable[[], None]]] = []


def central_mirror() -> NodeStateMirror:
    """The copy of what Nodes state that this test's Central reads, made on first use; it stamps what
    it hears with the wall clock, as Central's does."""
    if not _COPY:
        mirror = NodeStateMirror(clock=_HEARD_AT)
        _COPY.append((mirror, read_by_default(mirror)))
    return _COPY[0][0]


@contextmanager
def heard_ago(seconds: float) -> Iterator[None]:
    """What Central hears inside is stamped `seconds` before now: a value long heard."""
    _HEARD_AT.ago = seconds
    try:
        yield
    finally:
        _HEARD_AT.ago = 0.0


def forget_central_mirror() -> None:
    """Back to the process's own default copy (tests/conftest.py, after each test)."""
    while _COPY:
        _COPY.pop()[1]()


def stated(device_id: str, line: str, key: str, value: bytes, headers: Mapping[str, str] = MappingProxyType({})) -> Read:
    """Central hears `device_id`'s `line` put `value` under its state `key`; the Read it heard."""
    token, stream = Token(EPOCH, next(_SEQUENCE)), state_stream(line)
    read = Read(token, state_prefix(line) + key, dict(headers), value)
    central_mirror().device(device_id).stated(stream, (read,))
    return read


def link_commits(db: Any, serial: str, pipe: Pipe, stream: str, batch: Batch,
                 judges: Mapping[str, Any] = MappingProxyType({})) -> None:
    """The worker's `pipe` link drains `batch` of `serial`'s `stream`, as Central hears it: each Read of a
    state stream into the test's copy (`central_mirror`), then the link store's commit, its judges run."""
    if stream.startswith("KV_"):
        device_id = device_id_for_serial(serial)
        assert device_id is not None, serial
        reads = tuple(item for item in batch.items if isinstance(item, Read))
        if reads:
            central_mirror().device(device_id).stated(stream, reads)
    _in_a_thread(PgLinkStores(db, dict(judges)).store(serial, pipe).commit(stream, batch))


def link_reached(db: Any, serial: str, pipe: Pipe, epochs: Mapping[str, str]) -> None:
    """The worker's `pipe` link reads `serial`'s bus, whose state streams of that pipe are `epochs`, as
    Central hears it: the test's copy drops that pipe's streams not there or of another epoch (a watch
    hears it so), then the link store marks the pipe reached."""
    device_id = device_id_for_serial(serial)
    assert device_id is not None, serial
    mirror = central_mirror()
    of_pipe = {state_stream(line.name) for line in STORE_LINES.values() if line.pipe is pipe}
    kept = {stream: epoch for stream, epoch in mirror.epochs(device_id).items()
            if stream not in of_pipe and stream in {state_stream(line.name) for line in STORE_LINES.values()}}
    mirror.device(device_id).epochs({**kept, **epochs})
    _in_a_thread(PgLinkStores(db, {}).store(serial, pipe).reached(epochs))


def says(registry: Any, serial: str, line: str, key: str, value: bytes, judges: Mapping[str, Any] = MappingProxyType({}),
         headers: Mapping[str, str] = MappingProxyType({})) -> None:
    """`serial`'s `line` puts `value` under its state `key` (`judges`: Central's, by stream, as its worker wires them)."""
    token = Token(EPOCH, next(_SEQUENCE))
    read = Read(token, state_prefix(line) + key, dict(headers), value)
    link_commits(registry.db, serial, STORE_LINES[line].pipe, state_stream(line), Batch((read,), token, False), judges)


def node_says(registry: Any, state: NodeState) -> None:
    says(registry, state.serial, HOST_LINE, HOST_NODE_KEY, encode_node_state(state))


def player_says(registry: Any, serial: str, state: PlayerState) -> None:
    says(registry, serial, APPS_LINE, PLAYER_STATE_KEY, encode_player_state(state))


def port_says(registry: Any, serial: str, state: PortState) -> None:
    says(registry, serial, "display", port_state_key(state.output_id), encode_port_state(state))


def display_says(registry: Any, serial: str, state: DisplayState) -> None:
    says(registry, serial, "display", display_state_key(state.output_id), encode_display_state(state))


def frames_say(registry: Any, serial: str, *reports: FrameReport) -> None:
    says(registry, serial, PLAYER_LINE, FRAMES_KEY, encode_frame_reports(FrameReports(frames=reports)))


def on_the_hub(registry: Any, *serials: str, linked: bool = True, at: float = 900.0) -> None:
    """Central's hub answers, its worker runs, and it holds (or has lost) the leaf of each of `serials`."""
    with registry.db.transaction() as conn:
        record_presence_in(conn, {device_id_for_serial(serial): linked for serial in serials}, at)
        record_hub_reachable_in(conn, True, times=DatabaseTransactionClock())
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")


def read_by_central(registry: Any, serial: str) -> None:
    """Central's links have read `serial`'s bus since it started, every line of it."""
    for pipe in {line.pipe for line in STORE_LINES.values()}:
        link_reached(registry.db, serial, pipe,
                     {state_stream(line.name): EPOCH for line in STORE_LINES.values() if line.pipe is pipe})


def hardware(registry: Any, status: SchedulerStatus = SchedulerStatus.OK,
             steps: Mapping[JobName, StepHealth] = MappingProxyType({})) -> NodeObservations:
    """The fleet host read as central/app.py wires it, over a scheduler that stands at `status`."""
    return NodeObservations(registry.db, lambda: SchedulerFacts(status, steps, registry.clock.utc()))


def node_state(serial: str, **changes: Any) -> NodeState:
    return NodeState(**{"serial": serial, "version": "v1.2.3", "boot": BOOT, "kind": "Raspberry Pi 5", "wrong": (),
                        **changes})


def player_state(word: PlayerWord = PlayerWord.RUNNING, **changes: Any) -> PlayerState:
    run = RUN if word in (PlayerWord.RUNNING, PlayerWord.NOT_RESPONDING) else None
    return PlayerState(**{"state": word, "boot": BOOT, "run": run, "version": "1.2.3", "notes": (), "last_restart": None,
                          **changes})


def port_state(output_id: str = PORT, **changes: Any) -> PortState:
    """A connected port with its picture on it, with `changes` on top."""
    return PortState(**{"output_id": output_id, "connection": PortConnection.CONNECTED, "picture_size": (1920, 1080),
                        "picture": PortPicture.DRAWN, "why_nothing": None, "picture_due_since": SINCE,
                        "nothing_since": None, **changes})


def black_port(output_id: str = PORT, **changes: Any) -> PortState:
    """A connected port nothing has been drawn on for the allowed time, with `changes` on top."""
    return port_state(output_id, **{"picture": PortPicture.NOTHING, "nothing_since": SINCE, **changes})


def port_out(output_id: str = PORT) -> PortState:
    return port_state(output_id, connection=PortConnection.DISCONNECTED, picture_size=None,
                      picture=PortPicture.NOTHING, picture_due_since=None)


# What the display controller's stop step leaves of a port once nobody speaks for it.
UNKNOWN_PORT: Final = port_state(connection=PortConnection.CANT_TELL, picture_size=None, picture=PortPicture.CANT_TELL,
                                 picture_due_since=None)


def display_state(output_id: str = PORT, word: DisplayWord = DisplayWord.ON, **changes: Any) -> DisplayState:
    return DisplayState(**{"output_id": output_id, "state": word, "identity": MNN, "drops_signal_when_off": False,
                           "last_answered": None if word is DisplayWord.CANT_TELL else SINCE,
                           "last_power_change": None, **changes})


def frame_report(frame_id: str, output_id: str = PORT, *, showing: bool = True, generation: int = 1,
                 not_drawn: PlayerReason | None = None, **changes: Any) -> FrameReport:
    return FrameReport(**{"frame_id": frame_id, "generation": generation, "output_id": output_id, "showing": showing,
                          "light_lux": None,
                          "not_drawn": None if not_drawn is None else FrameNotDrawn(reason=not_drawn, since=SINCE),
                          **changes})


# What a Node states for each catalogue code (contracts/node_faults.py) of a wall screen: its Player,
# and the port's reason or the Player's own for the Frame (None: neither). A stopped, frozen or
# starved Player leaves a black port here, as it does once its last picture is gone.
DARK: Final[Mapping[str, tuple[PlayerState, PortReason | PlayerReason | None]]] = MappingProxyType({
    "app_absent": (player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED, wrong_since=SINCE), None),
    "app_unresponsive": (player_state(PlayerWord.NOT_RESPONDING, wrong_since=SINCE), None),
    "app_descriptor_limit": (player_state(notes=(PlayerNote.OUT_OF_OPEN_FILES,), wrong_since=SINCE), None),
    "screen_not_told": (player_state(), PortReason.NO_PLAYER),
    "no_frame_placed": (player_state(), PortReason.NO_FRAME_PLACED),
    "frame_no_renderer": (player_state(notes=(PlayerNote.CANNOT_DRAW,)), PlayerReason.PLAYER_CANNOT_DRAW),
    "frame_cannot_draw": (player_state(), PlayerReason.PHOTO_CANNOT_BE_DRAWN),
    "frame_no_plan": (player_state(), PlayerReason.NO_PLAN),
    "frame_no_time": (player_state(), PlayerReason.NO_TIME),
    "frame_not_started": (player_state(), PlayerReason.WAITING_TO_START),
    "frame_no_photo": (player_state(), PlayerReason.PHOTO_NOT_ARRIVED),
    "frame_no_content": (player_state(), PlayerReason.NO_PHOTO_FOR_IT),
    "nothing_to_show": (player_state(), None),
})


def goes_dark(registry: Any, serial: str, code: str, frame: FrameReport) -> None:
    """`serial` states what makes its port of `frame` dark with `code`; `frame` as its Player would
    report it, its reason added."""
    player, reason = DARK[code]
    player_says(registry, serial, player)
    port_says(registry, serial, black_port(
        frame.output_id, why_nothing=reason if isinstance(reason, PortReason) else None))
    frames_say(registry, serial, frame_report(
        frame.frame_id, frame.output_id, showing=False, generation=frame.generation,
        not_drawn=reason if isinstance(reason, PlayerReason) else None))
