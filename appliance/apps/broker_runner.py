"""Base-owned cold-start composition root from a protected exact boot handoff. It starts before the
Player's software is prepared, so someone speaks for the Player from the handoff on (decision 0038):
Starting up while the Node's start goes on, Stopped when that failed, and started once it is done
(`BrokerLoop._cold_start`)."""
from __future__ import annotations

import argparse
import logging
import queue
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final
from uuid import UUID

from appliance.apps.broker import AppEffectBroker, ColdStart, EffectRecord, ForeignAppUnit
from appliance.apps.bus import APPS_SLICE, BusPlayerLine, apps_session
from appliance.apps.descriptors import DESCRIPTOR_SAMPLE_MS, descriptor_use
from appliance.apps.display_runs import DisplayRuns
from appliance.apps.held_run import HeldRunDriver
from appliance.apps.last_word import write_last_word
from appliance.apps.lifecycle_storage import FileEffectJournal
from appliance.apps.player_state import KeptRun, PlayerJudge, ProbeFact
from appliance.apps.probe import AppRunKey
from appliance.apps.probe_channel import ProbeThread
from appliance.apps.probe_listener import ProbeListener
from appliance.apps.process_linux import SystemdAppProcessDriver
from appliance.apps.restart import CurrentPlayer, RestartAsks
from appliance.feed import Feed, answer_feed_read
from appliance.feed_socket import FEED_READERS, FEEDS_GROUP, FeedListener
from appliance.kernel.app_facts import (
    APP_OBSERVATION_FAILED,
    PLAYER_STATED,
    NotDrawnFact,
    PlayerStated,
)
from appliance.kernel.boot_store import BootStore
from appliance.kernel.clock import boot_id, boottime_ms, wall_ms
from appliance.kernel.node_start import NodeStart
from contracts.app_environment import AppEnvironmentRefV2
from contracts.layers import PlayerWord, StartStepName
from contracts.node_app_link import PROBE_SOCKET
from contracts.node_player import PlayerState
from contracts.since_clock import SinceClock
from contracts.strict_json import loads_object

# The broker's node feed (audience node), for what chooses the card: the Player as stated, as it is on
# the bus (appliance/apps/bus.py, decision 0038), with why it draws nothing on a Frame, so the card is
# drawn with the bus stopped; an app the broker cannot observe; the probe channel's state.
FEED_CAPACITY = 512
FEED_SOCKET = Path("/run/photo-wall-app-feed/feed.sock")
MAX_FEED_REPLY = 65536  # a reader's receive buffer (the card chooser's MAX_FEED_REPLY)
RUN_RECORD = "player-run"  # the boot store's record of what outlives the broker of a run (`RunRecord`)
# After an observation fault (the driver could not tell the app's state), the boot's owner
# observes again after these waits, consecutive faults stepping through them; a clean observation
# starts over. Short: such a fault is a moment between states, and the broker never exits over it.
OBSERVATION_BACKOFF_MS: Final[tuple[int, ...]] = (1_000, 2_000, 5_000, 10_000)
START_UNITS_SECONDS: Final = 5     # how often PID1's failed units are read while the start goes on
LOG = logging.getLogger(__name__)


class RunRecord:
    """The judge's `KeptRun` in the broker's boot store (RUN_RECORD), written when it changes, so a
    broker that starts again within the boot states a dead or frozen Player as the one before it did,
    since the same time (issue #137)."""

    def __init__(self, store: BootStore) -> None:
        self._store = store
        self.kept: KeptRun | None = None     # what the store holds; None: nothing, or nothing readable
        try:
            record = store.read(RUN_RECORD)
            self.kept = None if record is None else KeptRun.of_document(record)
        except ValueError as error:
            # The record only spares a reader the wait: one that cannot be read never stops the
            # broker, nor the app's cold start. The first known turn writes it again (a run gone
            # before this start is then timed from that turn).
            LOG.warning("broker: the kept run cannot be read (%s); starting without it", error)

    def keep(self, kept: KeptRun | None) -> None:
        """A failed write poisons the store, which the effect journal shares, and the broker exits
        as on any failed boot store write: effects never follow uncertain storage."""
        if kept is not None and kept != self.kept:
            self._store.write(RUN_RECORD, kept.document())
            self.kept = kept


class PlayerStatement:
    """What the judge says of the Player, handed to both readers: the bus line (`line`, every time;
    it drops what it already said) and the node feed, whose every page carries `document`. What must
    outlive this broker goes to `keep` first (`RunRecord.keep`). Stated once when made, so neither
    reader ever finds nothing."""

    document: PlayerStated

    def __init__(self, judge: PlayerJudge, line: Callable[[PlayerState], None],
                 keep: Callable[[KeptRun | None], None], clock: Callable[[], int] = boottime_ms) -> None:
        self.judge, self._line, self._keep, self._clock = judge, line, keep, clock
        self.state()

    def state(self) -> PlayerState:
        """State the Player now."""
        stated = self.judge.state(self._clock())
        self._keep(self.judge.kept)
        self._line(stated)
        run = self.judge.last_run
        self.document = {"state": stated.state.value,
                         "why": None if stated.why_stopped is None else stated.why_stopped.value, "notes": [note.value for note in stated.notes],
                         "run": None if run is None else run.document(), "since_ms": self.judge.since_ms,
                         "frames": [NotDrawnFact(**frame) for frame in self.judge.frames]}
        return stated


def player_statement(store: BootStore, driver, record: EffectRecord | None, line: Callable[[PlayerState], None],
                     *, boot: UUID, version: str, clock: Callable[[], int] = boottime_ms,
                     wall: Callable[[], int] = wall_ms) -> PlayerStatement:
    """The Player's statement as a broker begins it. One that started again within the boot goes on
    from the journal (`record`), the launch's run and what the broker before it kept of that run. A
    launch record that cannot be read is no news: the run is the kept one's."""
    runs = RunRecord(store)
    found = None
    if record is not None:
        try:
            launch = driver.launched()
            found = None if launch is None else AppRunKey.of_launch(launch)
        except (OSError, ValueError):
            if store.failed:
                raise
            LOG.warning("broker: the launch record cannot be read at the start", exc_info=True)
            found = None if runs.kept is None else runs.kept.run
    judge = PlayerJudge(boot=boot, version=version, restart=None if record is None else record.restart,
                        found=found, kept=runs.kept, clock=SinceClock(running_ms=clock, wall_ms=wall),
                        could_not_start=record is not None and record.phase == "effect_unknown")
    return PlayerStatement(judge, line, runs.keep, clock)


def answer_broker_feed(feed: Feed, player: PlayerStatement, request: dict) -> dict:
    """The feed's `events` answer and the Player as stated at the reply (PLAYER_STATED), on every
    read: the one place a feed reader learns of the Player."""
    return {**answer_feed_read(feed, request), PLAYER_STATED: player.document}


def feed_listener(feed: Feed, player: PlayerStatement, path: Path = FEED_SOCKET, *, owner_uid: int = 0,
                  group: int = FEEDS_GROUP, **seams) -> FeedListener:
    """The broker's node feed socket: root-owned, group pw-node-feeds, read by root and
    pw-health only (`seams`: the kernel listener's `peer` and `kind`, for tests). Served on the
    loop's thread (`BrokerLoop.turn`), so a page's statement and its events agree."""
    return FeedListener(path, owner_uid=owner_uid, group=group, readers=FEED_READERS,
                        answer=lambda request: answer_broker_feed(feed, player, request),
                        max_reply=MAX_FEED_REPLY, **seams)


class BrokerLoop:
    """One main-loop turn. Every blocking call (systemctl) lives here, never in the probe thread;
    the loop publishes the current app run to the probe thread each turn. Each turn gives the
    Player's judge what it found (the launch's run, the run found now, the journal's record, the
    run's open files and what the probe thread heard, `heard`), states the Player (`player`), and
    tells Display the current run (`display`, a `DisplayRuns`: sent only when it changed or Display's
    controller is new). Until the journal holds a record, each turn reads how far the Node's start got
    (`start`) and makes the boot's one cold start (`command`) once it is done. Nothing here kills or
    restarts the app by itself (issue #125). A person's
    Restart (decision 0036) is the one exception, and it is a person's: each turn hands the ask the
    bus method accepted (`asks`) to the broker once (`AppEffectBroker.restart`: one stop, one start,
    never repeated). While the Player is not Running, each turn begins with a full look (`look_again`,
    `HeldRunDriver`): a process that no longer answers may have outlived its unit."""

    def __init__(self, *, broker, store, driver, listener, probes: ProbeThread,
                 feeds: FeedListener, display: DisplayRuns, player: PlayerStatement,
                 heard: queue.SimpleQueue[ProbeFact], asks: RestartAsks, command: ColdStart,
                 start: NodeStart, look_again: Callable[[], None], record: EffectRecord | None = None,
                 clock: Callable[[], int] = boottime_ms, proc: Path = Path("/proc")):
        self.broker, self.store, self.driver = broker, store, driver
        self.listener, self.probes, self.feeds = listener, probes, feeds
        self.display, self.player, self.heard, self.asks = display, player, heard, asks
        self.command, self.start, self.look_again = command, start, look_again
        self.record = record    # the journal's record, as the broker last answered it
        self.display_restarting = False  # Display's own restart took the run (`_display_took_it`)
        self.clock, self.proc = clock, proc
        self.sampled: tuple[AppRunKey, int] | None = None  # the run whose descriptors were sampled, and when
        self.observation_fault: str | None = None  # the boot owner's last fault, until it clears
        self.faults = 0  # consecutive observation faults
        self.observe_after = 0  # boot ms before which the boot owner does not observe again

    def turn(self) -> None:
        self.probes.check()
        if self.record is None:
            self._cold_start()
        self._ask()
        self._reconcile()
        self.listener.serve_one()
        known, current = self._observe()
        if known:
            run = None if current is None else AppRunKey.of(current)
            self._judge(run)
            self.display.tell(run)
            self.probes.publish_run(run)
        self._hear()
        stated = self.player.state()
        if stated.state is not PlayerWord.RUNNING:
            self.look_again()
        if known:
            self.asks.current(CurrentPlayer(stated.boot, self.record is not None, stated.run))
        self._settle()
        self.feeds.serve()

    def _cold_start(self) -> None:
        """Start the Player once the Node's start is done. Until then it has nothing to start: say so
        when that start failed. A cold start that cannot be made at all exits, as a failed store does."""
        step = self.start.step()
        if step is None:
            return
        if step.fault is not None:
            self.player.judge.not_prepared(self.clock())
        elif step.step is StartStepName.DONE:
            self.record = self.broker.cold_start(self.command)

    def _judge(self, run: AppRunKey | None) -> None:
        """Give the judge a known turn: what the launch started, what is found now (`run`), and the
        run's open files when a sample is due."""
        self.display_restarting = run is None and self._display_took_it()
        self.player.judge.turn(launched=self._launch_run(run), current=run, record=self.record, now_ms=self.clock(),
                               display_restarting=self.display_restarting)
        if run is not None:
            self._sample(run)

    def _display_took_it(self) -> bool:
        """`AppEffectBroker.display_restarting` of an absent run; a launch record that cannot be read
        this turn tells nothing, so the last answer stands."""
        if self.record is None or self.record.phase != "exited":
            return False
        try:
            return self.broker.display_restarting()
        except (OSError, ValueError):
            if self.store.failed:
                raise
            return self.display_restarting

    def _hear(self) -> None:
        """Give the judge what the probe thread heard since the last turn. After `_judge`, so what a
        new run said counts for it."""
        while True:
            try:
                fact = self.heard.get_nowait()
            except queue.Empty:
                return
            self.player.judge.heard(fact, self.clock())

    def _ask(self) -> None:
        """Hand the ask a person's Restart left waiting to the broker, once. An ask the broker did
        not take (a fault writing it, or no launch yet) is over: nothing asks again."""
        ask = self.asks.take()
        if ask is None:
            return
        LOG.warning("broker: a person asked for the app to restart (request %s)", ask.request_id)
        try:
            record = self.broker.restart(ask.request_id)
        except (OSError, ValueError, subprocess.SubprocessError):
            if self.store.failed:
                raise
            LOG.warning("broker: the restart was not begun", exc_info=True)
            record = None
        if record is None or record.restart is None or record.restart.request_id != ask.request_id:
            self.asks.settle(ask.request_id)
        else:
            self.record = record

    def _stopped(self, record: EffectRecord) -> None:
        """A person's Restart has stopped the old run and is about to start the new one, which takes
        seconds: say so now (`AppEffectBroker.reconcile`)."""
        self.record = record
        self._judge(None)
        self.player.state()

    def _settle(self) -> None:
        """End a restart that is no longer in flight, once its end is stated: the next ask is a new one."""
        restart = None if self.record is None else self.record.restart
        if restart is not None and not restart.in_flight:
            self.asks.settle(restart.request_id)

    def _reconcile(self) -> None:
        """The boot owner's turn. No observed state is fatal: a fault is reported once per reason
        on the node feed (`app_observation_failed`, for who reads it at the Node) and in the journal, and
        observed again after OBSERVATION_BACKOFF_MS; a unit that is not the launch's is stopped
        and nothing starts in its place. Only a failed boot store exits."""
        now = self.clock()
        if now < self.observe_after:
            return
        try:
            self.record = self.broker.reconcile(stopped=self._stopped)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if self.store.failed:
                raise
            if isinstance(error, ForeignAppUnit):
                self._stop_foreign()
            reason = str(error) if isinstance(error, ValueError) else type(error).__name__
            if reason != self.observation_fault:
                LOG.warning("broker: the app could not be observed (%s); observing again on a backoff",
                            reason)
                self.probes.feed.append(APP_OBSERVATION_FAILED, {"reason": reason})
            self.observation_fault = reason
            self.observe_after = now + OBSERVATION_BACKOFF_MS[min(self.faults, len(OBSERVATION_BACKOFF_MS) - 1)]
            self.faults += 1
        else:
            self.observation_fault, self.faults = None, 0

    def _stop_foreign(self) -> None:
        """A unit under the app's name that is not the launch's: stop it (logged), never adopt it."""
        LOG.warning("broker: stopping an app unit that is not its launch's")
        try:
            self.driver.stop_foreign()
        except (OSError, subprocess.SubprocessError):
            LOG.warning("broker: the stop was not accepted; asking again on a later turn", exc_info=True)

    def _launch_run(self, run: AppRunKey | None) -> AppRunKey | None:
        """The run the current launch started: `run` (the turn's current run) when there is one,
        else the driver's launch record's (`AppRunKey.of_launch`); None with no launch, or when
        the record cannot be read this turn, which tells the judge nothing: the run it knows, and
        since when it is gone, stand."""
        if run is not None:
            return run
        try:
            launch = self.driver.launched()
        except (OSError, ValueError):
            if self.store.failed:
                raise
            return None
        return None if launch is None else AppRunKey.of_launch(launch)

    def _sample(self, run: AppRunKey) -> None:
        """The current run's open files, every DESCRIPTOR_SAMPLE_MS, to the judge."""
        now = self.clock()
        if self.sampled is not None and self.sampled[0] == run and now - self.sampled[1] < DESCRIPTOR_SAMPLE_MS:
            return
        self.sampled = run, now
        try:
            use = descriptor_use(self.proc, run.pid, run.start_ticks)
        except OSError:
            return
        if use is not None:
            self.player.judge.descriptors(run, use.open, use.soft_limit, now)

    def _observe(self):
        """(known, current): one more `driver.current()` this turn (while the run it holds lives,
        one kernel call: `HeldRunDriver`); unknown when it cannot be read."""
        try:
            return True, self.driver.current()
        except (OSError, ValueError):
            if self.store.failed:
                raise
            return False, None


def app_driver(store: BootStore, **measured: str) -> HeldRunDriver:
    """The broker's driver: systemd's, with the current run held (decision 0046)."""
    return HeldRunDriver(SystemdAppProcessDriver(Path("/run/photo-wall-node-storage/app-roots"), store, **measured))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("/run/photo-wall-node/cold.json"))
    parser.add_argument("--last-word", action="store_true",
                        help="the unit's stop step: leave the Player's statement reading Can't tell")
    args = parser.parse_args()
    if args.last_word:
        write_last_word()
        return
    info = args.config.lstat()
    if args.config.is_symlink() or info.st_uid != 0 or info.st_mode & 0o077:
        raise ValueError("cold_configuration_ownership")
    value = loads_object(args.config.read_bytes(), max_bytes=16384)
    if value is None or set(value) != {"boot_id", "offer_id", "operation_id", "environment", "base_abi", "graphics_abi", "plugin_abi"}:
        raise ValueError("cold_configuration_invalid")
    kernel_boot_id = boot_id()
    if UUID(value["boot_id"]) != kernel_boot_id:
        raise ValueError("cold_boot_mismatch")
    environment = AppEnvironmentRefV2(**value["environment"])
    store = BootStore(Path("/run/photo-wall-app-broker"), boot_id=kernel_boot_id,
                      policy={"offer_id": value["offer_id"], "environment": value["environment"]})
    measured = {key: value[key] for key in ("base_abi", "graphics_abi", "plugin_abi")}
    driver = app_driver(store, **measured)
    broker = AppEffectBroker(boot_id=kernel_boot_id, offer_id=UUID(value["offer_id"]),
                            authorized_environment=environment,
                            journal=FileEffectJournal(store), driver=driver)
    feed = Feed(FEED_CAPACITY)
    heard: queue.SimpleQueue[ProbeFact] = queue.SimpleQueue()
    probes = ProbeThread(feed, heard=heard.put)
    listener = ProbeListener(driver, Path(PROBE_SOCKET), probes=probes)
    # A broker that started again within this boot goes on from the journal, its newest ask, which
    # it serves no second time, included.
    record = broker.journal.current()
    asks = RestartAsks(None if record is None else record.restart, boot=str(kernel_boot_id))
    # The apps line's session: it connects on its own thread forever, so the broker never waits on
    # the bus.
    session = apps_session(APPS_SLICE.digest, asks)
    player = player_statement(store, driver, record, BusPlayerLine(session).state,
                              boot=kernel_boot_id, version=environment.deb_version)
    feeds = feed_listener(feed, player)
    try:
        session.start()
        probes.start()
        loop = BrokerLoop(broker=broker, store=store, driver=driver, listener=listener, probes=probes,
                          feeds=feeds, display=DisplayRuns(), player=player, heard=heard, asks=asks,
                          command=ColdStart(UUID(value["operation_id"]), kernel_boot_id, UUID(value["offer_id"]),
                                            environment),
                          start=NodeStart(units_every_s=START_UNITS_SECONDS), look_again=driver.look_again,
                          record=record)
        while True:
            loop.turn()
            time.sleep(0.1)
    finally:
        session.stop()
        probes.close()
        feeds.close()
        listener.close()
        store.close()


if __name__ == "__main__":
    main()
