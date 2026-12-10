"""The broker's probe thread: its own selector and deadline timer, so probe timing never
waits on the main loop (which blocks on systemctl and HTTP).

The main loop hands over admitted channels (`adopt`) and publishes the current app run each
turn (`publish_run`). This thread only measures: it sends a nonce every T on
the current run's channel, matches answers, and hands what it hears of the Player to `heard`
(`appliance.apps.player_state.ProbeFact`: it answered, it ran out of misses, the renderer it named,
whether it can draw), on this thread. The broker feed gets the channel's own state (`probe_channel`)
and the Frames the Player states black (`app_frames_black`). It never calls systemctl, HTTP, the
store or the driver. A channel is judged
against every publication after its adoption: one whose run is not the published run is
closed.
Nothing acts on an unanswered run (issue #125): the Player is stated Not responding, a person recovers it.
"""
from __future__ import annotations

import logging
import secrets
import selectors
import socket
import threading
from collections.abc import Callable
from dataclasses import dataclass

from appliance.apps.player_state import Answered, CannotDraw, ProbeFact, RendererNamed, Unanswered
from appliance.apps.probe import (
    SHIPPED_TIMING,
    AppRunKey,
    ProbeClock,
    ProbeTiming,
)
from appliance.feed import Feed
from appliance.kernel.app_facts import APP_FRAMES_BLACK
from appliance.kernel.clock import boottime_ms
from contracts.node_app_link import (
    MAX_NODE_LINK_BYTES,
    FrameBlackCause,
    NodeFramesBlackMalformed,
    NodeFramesBlackV2,
    NodeRendererV2,
    encode_node_probe,
    parse_node_probe_reply,
)

LOG = logging.getLogger(__name__)


@dataclass(slots=True)
class _Channel:
    connection: socket.socket
    run: AppRunKey
    adopted_at: int  # publication sequence when the main loop handed it over


class ProbeThread:
    def __init__(self, feed: Feed, *, heard: Callable[[ProbeFact], None], clock: Callable[[], int] = boottime_ms,
                 timing: ProbeTiming = SHIPPED_TIMING):
        self.feed, self._heard, self._now, self.timing = feed, heard, clock, timing
        self._lock = threading.Lock()
        # Main loop -> thread (under the lock).
        self._publication: tuple[int, AppRunKey | None] = (0, None)
        self._adoptions: list[_Channel] = []
        # Thread-owned.
        self._applied = 0
        self._probes: ProbeClock | None = None
        self._channel: _Channel | None = None
        self._deadline: int | None = None  # the next turn's; set by the first pass
        self._stopping = False
        self._selector = selectors.DefaultSelector()
        self._wake_reader, self._wake_writer = socket.socketpair()
        self._wake_reader.setblocking(False)
        self._wake_writer.setblocking(False)
        self._selector.register(self._wake_reader, selectors.EVENT_READ, None)
        self._thread = threading.Thread(target=self._run, name="broker-probe", daemon=True)

    # -- main loop side -------------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def check(self) -> None:
        """Raise if the thread stopped: probes must never silently cease."""
        if not self._thread.is_alive():
            raise RuntimeError("probe_thread_stopped")

    def close(self) -> None:
        with self._lock:
            self._stopping = True
        self._wake()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
        with self._lock:
            pending, self._adoptions = self._adoptions, []
        for channel in pending:
            channel.connection.close()
        if self._channel is not None:
            self._channel.connection.close()
            self._channel = None
        self._selector.close()
        self._wake_reader.close()
        self._wake_writer.close()

    def adopt(self, connection: socket.socket, run: AppRunKey) -> None:
        """Take an admitted `probe_open` connection for `run`; the caller must not close it."""
        with self._lock:
            if self._stopping:
                connection.close()
                return
            self._adoptions.append(_Channel(connection, run, self._publication[0]))
        self._wake()

    def publish_run(self, run: AppRunKey | None) -> None:
        """The main loop's current app run, every turn."""
        with self._lock:
            sequence, previous = self._publication
            self._publication = (sequence + 1, run)
        if run != previous:
            self._wake()

    def _wake(self) -> None:
        try:
            self._wake_writer.send(b"\0")
        except OSError:
            pass  # a full wake pipe already wakes the thread; a closed one is shutting down

    # -- probe thread ---------------------------------------------------------------------

    def _run(self) -> None:
        self._deadline = self._now() + self.timing.period_ms
        while True:
            with self._lock:
                if self._stopping:
                    return
            self._selector.select(max(0, self._deadline - self._now()) / 1000)  # wait only
            self.step(self._now())

    def step(self, now: int) -> None:
        """One pass at `now`: read what is ready (a wake, an answer), apply the main loop's
        handover, and run the turn if its deadline is due. The thread runs a pass after every
        wait; a test drives an unstarted thread with its own clock instead."""
        for key, _ in self._selector.select(0):
            if key.data is None:
                try:
                    self._wake_reader.recv(4096)
                except BlockingIOError:
                    pass
            elif self._channel is not None and key.fileobj is self._channel.connection:
                self._receive()
        period = self.timing.period_ms
        if self._deadline is None:
            self._deadline = now + period
        self._apply(now)
        if now >= self._deadline:
            # A turn more than T/2 behind its deadline: this thread stalled, not the app.
            self._turn(now, late=now - self._deadline > period // 2)
            self._deadline += period
            if self._deadline <= now:
                self._deadline = now + period

    def _apply(self, now: int) -> None:
        with self._lock:
            sequence, run = self._publication
            adoptions, self._adoptions = self._adoptions, []
        if sequence != self._applied:
            self._applied = sequence
            current = self._probes.run if self._probes is not None else None
            if run != current:
                self._probes = ProbeClock(run, now, timing=self.timing) if run is not None else None
        for channel in adoptions:
            self._close("superseded")  # one channel: the newest open wins
            try:
                channel.connection.setblocking(False)
                self._selector.register(channel.connection, selectors.EVENT_READ, "channel")
            except (OSError, ValueError):
                channel.connection.close()
                continue
            self._channel = channel
            self.feed.append("probe_channel", {"run": channel.run.document(), "state": "open"})
        if (self._channel is not None and self._applied > self._channel.adopted_at
                and self._channel.run != run):
            self._close("run_changed")

    def _turn(self, now: int, *, late: bool) -> None:
        probes = self._probes
        if probes is None:
            return
        if probes.turn(now, late=late):
            self._heard(Unanswered(probes.run))
        if self._channel is not None and self._channel.run == probes.run:
            nonce = secrets.token_hex(32)
            if self._send(encode_node_probe(nonce)):
                probes.sent(nonce)

    def _receive(self) -> None:
        channel = self._channel
        try:
            raw = channel.connection.recv(MAX_NODE_LINK_BYTES + 1)
        except BlockingIOError:
            return
        except OSError:
            self._close("error")
            return
        if not raw:
            self._close("eof")
            return
        try:
            reply = parse_node_probe_reply(raw)
        except NodeFramesBlackMalformed:
            LOG.warning("broker: frames black report refused")  # the report, never the channel
            return
        except ValueError:
            self._close("protocol")  # anything but the Player's three packets ends the channel
            return
        if isinstance(reply, NodeFramesBlackV2):  # never progress
            self.feed.append(APP_FRAMES_BLACK, {"run": channel.run.document(), "frames": [
                {"output": frame.output_id, "cause": frame.cause.value} for frame in reply.frames]})
            self._heard(CannotDraw(channel.run, any(
                frame.cause is FrameBlackCause.NO_RENDERER for frame in reply.frames)))
            return
        if isinstance(reply, NodeRendererV2):  # never progress
            self._heard(RendererNamed(channel.run, reply.renderer))
            return
        probes = self._probes
        if probes is not None and probes.run == channel.run and probes.answered(reply.nonce):
            self._heard(Answered(channel.run))

    def _send(self, packet: bytes) -> bool:
        try:
            return self._channel.connection.send(packet, socket.MSG_DONTWAIT) == len(packet)
        except BlockingIOError:
            return False  # the Player is not reading: this probe goes unsent and unanswered
        except OSError:
            self._close("error")
            return False

    def _close(self, reason: str) -> None:
        channel, self._channel = self._channel, None
        if channel is None:
            return
        try:
            self._selector.unregister(channel.connection)
        except (KeyError, ValueError):
            pass
        channel.connection.close()
        self.feed.append("probe_channel", {"run": channel.run.document(), "state": "closed"})
        LOG.info("broker: probe channel closed (%s)", reason)


__all__ = ["ProbeThread"]
