"""Base-owned cold-start composition root from a protected exact boot handoff."""
from __future__ import annotations

import argparse
import logging
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final
from uuid import UUID

from appliance.apps.broker import AppEffectBroker, ColdStart, ForeignAppUnit, Restart
from appliance.apps.bus import APPS_SLICE, BusRestartLine, apps_session
from appliance.apps.descriptors import DESCRIPTOR_SAMPLE_MS, descriptor_use
from appliance.apps.display_runs import DisplayRuns
from appliance.apps.lifecycle_storage import FileEffectJournal
from appliance.apps.probe import UNSEEN_INVOCATION, AppRunKey
from appliance.apps.probe_channel import ProbeThread
from appliance.apps.probe_listener import ProbeListener
from appliance.apps.process_linux import SystemdAppProcessDriver
from appliance.apps.restart import RestartAsks, RestartSteps
from appliance.feed import Feed, answer_feed_read
from appliance.feed_socket import FEED_READERS, FEEDS_GROUP, FeedListener
from appliance.kernel.app_facts import (
    APP_DESCRIPTORS,
    APP_OBSERVATION_FAILED,
    APP_RUN_STATE,
    AppRunState,
    run_state,
)
from appliance.kernel.boot_store import BootStore
from appliance.kernel.clock import boot_id, boottime_ms
from contracts.app_environment import AppEnvironmentRefV2
from contracts.node_app_link import PROBE_SOCKET
from contracts.strict_json import loads_object

# The broker's node feed (audience node): probe and run facts for the health judge. To Central the
# broker says one thing, on its bus line: the steps of a restart a person asked for
# (appliance/apps/bus.py, decision 0036); the run facts stay here (decision 0034, S4c).
FEED_CAPACITY = 512
FEED_SOCKET = Path("/run/photo-wall-app-feed/feed.sock")
MAX_FEED_REPLY = 65536  # a reader's receive buffer (the health judge's MAX_FEED_REPLY)
RUN_STATE_RECORD = "run-state"  # the boot store's record of the launch's run state (`RunFacts`)
# After an observation fault (the driver could not tell the app's state), the boot's owner
# observes again after these waits, consecutive faults stepping through them; a clean observation
# starts over. Short: such a fault is a moment between states, and the broker never exits over it.
OBSERVATION_BACKOFF_MS: Final[tuple[int, ...]] = (1_000, 2_000, 5_000, 10_000)
LOG = logging.getLogger(__name__)


class RunFacts:
    """The launch's run state (`appliance.kernel.app_facts` APP_RUN_STATE): the run the current
    launch started and since when a known turn has found it gone, handed whole to every read of
    the broker's node feed (`document`), never as a one-time event, so a judge that starts again
    takes the truth from its first page (issue #137). Kept in the broker's boot store
    (RUN_STATE_RECORD, written when it changes), so a broker that starts again within the boot
    hands out the same state and the first exit's time. A frozen or dead run changes nothing
    (issue #125)."""

    def __init__(self, store: BootStore) -> None:
        self.store = store
        self.run: AppRunKey | None = None
        self.exited_ms: int | None = None
        try:
            self.run, self.exited_ms = self._kept(store)
        except ValueError as error:
            # The record only spares a judge the wait: one that cannot be read never stops the
            # broker, nor the app's cold start. The first known turn writes the state again from
            # the launch record (an exit before this start is then timed from that turn).
            LOG.warning("broker: the kept run state cannot be read (%s); starting without it", error)

    @staticmethod
    def _kept(store: BootStore) -> tuple[AppRunKey | None, int | None]:
        """The run state RUN_STATE_RECORD holds ((None, None) before the first launch named a
        run); ValueError for anything `state` did not write."""
        record = store.read(RUN_STATE_RECORD)
        if record is None:
            return None, None
        if set(record) != {"state"}:
            raise ValueError("app_run_state")
        kept = run_state(record["state"])
        return (None, None) if kept is None else (AppRunKey.of_document(kept["run"]), kept["exited_ms"])

    def state(self, run: AppRunKey | None, launched: AppRunKey | None, now_ms: int) -> bool:
        """`launched` (the current launch's run) has started; it has exited, at `now_ms` on the
        first turn that finds it so, once `run` (the turn's current run) is None. Whether the
        launch's run changed.

        One run, one name: a launch's epoch alone (`UNSEEN_INVOCATION`, the launch record of a
        spawn `start` never saw) names the run a turn already saw of that launch, so the turn that
        finds it gone keeps the name it started with, never a second start. A turn that finds the
        run current again (an observation that briefly lost it) takes its exit back.

        A change is written to the boot store before the turn goes on. A failed write poisons the
        store, which the effect journal shares, and the broker exits as on any failed boot store
        write: effects never follow uncertain storage."""
        if (launched is not None and self.run is not None and launched.invocation_id == UNSEEN_INVOCATION
                and launched.app_epoch == self.run.app_epoch):
            launched = self.run
        changed = launched != self.run
        kept = (self.run, self.exited_ms)
        if changed:
            self.run, self.exited_ms = launched, None
        if self.run is not None:
            if run is None and self.exited_ms is None:
                self.exited_ms = now_ms
            elif run is not None:
                self.exited_ms = None
        if (self.run, self.exited_ms) != kept:
            self.store.write(RUN_STATE_RECORD, {"state": self.document()})
        return changed

    def document(self) -> AppRunState | None:
        return None if self.run is None else {"run": self.run.document(), "exited_ms": self.exited_ms}


def answer_broker_feed(feed: Feed, facts: RunFacts, request: dict) -> dict:
    """The feed's `events` answer and the whole run state current at the reply (APP_RUN_STATE),
    on every read: the one place a reader learns the run state."""
    return {**answer_feed_read(feed, request), APP_RUN_STATE: facts.document()}


def feed_listener(feed: Feed, facts: RunFacts, path: Path = FEED_SOCKET, *, owner_uid: int = 0,
                  group: int = FEEDS_GROUP, **seams) -> FeedListener:
    """The broker's node feed socket: root-owned, group pw-node-feeds, read by root and
    pw-health only (`seams`: the kernel listener's `peer` and `kind`, for tests). Served on the
    loop's thread (`BrokerLoop.turn`), so a page's run state and its events agree."""
    return FeedListener(path, owner_uid=owner_uid, group=group, readers=FEED_READERS,
                        answer=lambda request: answer_broker_feed(feed, facts, request),
                        max_reply=MAX_FEED_REPLY, **seams)


class BrokerLoop:
    """One main-loop turn. Every blocking call (systemctl) lives here, never in the probe thread;
    the loop publishes the current app run to the probe thread each turn. Every known turn also
    keeps the launch's run state (started, or gone and since when), judged from the driver's
    launch record and the turn's observation, and samples its open files (`appliance.kernel.app_facts`), and tells
    Display the current run (`display`, a `DisplayRuns`: sent only when it changed or Display's
    controller is new). Nothing here kills or restarts the app by itself (issue #125). A person's
    Restart app (decision 0036) is the one exception, and it is a person's: each turn hands the
    request the bus method accepted (`asks`) to the broker once (`AppEffectBroker.restart`: one
    stop, one start, never repeated) and states the restart's steps as the journal holds them
    (`restarts`)."""

    def __init__(self, *, broker, store, driver, listener, probes: ProbeThread,
                 feeds: FeedListener, display: DisplayRuns, facts: RunFacts | None = None,
                 asks: RestartAsks | None = None, restarts: RestartSteps | None = None,
                 clock: Callable[[], int] = boottime_ms, proc: Path = Path("/proc")):
        self.broker, self.store, self.driver = broker, store, driver
        self.listener, self.probes, self.feeds = listener, probes, feeds
        self.display = display
        self.facts = RunFacts(store) if facts is None else facts
        self.asks = RestartAsks() if asks is None else asks
        self.restarts = RestartSteps(lambda request_id, step: None) if restarts is None else restarts
        self.restart: Restart | None = None  # the broker's newest restart, as its last answer held it
        self.clock, self.proc = clock, proc
        self.sampled_at: int | None = None  # when the current run's descriptors were sampled
        self.observation_fault: str | None = None  # the boot owner's last fault, until it clears
        self.faults = 0  # consecutive observation faults
        self.observe_after = 0  # boot ms before which the boot owner does not observe again

    def turn(self) -> None:
        self.probes.check()
        self._ask()
        self._reconcile()
        self.listener.serve_one()
        known, current = self._observe()
        if known:
            run = None if current is None else AppRunKey.of(current)
            self._report_run(run, self._launch_run(run))
            self.display.tell(run)
            self.probes.publish_run(run)
        self._tell_restart()
        self.feeds.serve()

    def _ask(self) -> None:
        """Hand the request a person's Restart app left waiting to the broker, once. A request the
        broker did not take (a fault writing it, or no launch yet) is over: nothing asks again."""
        request_id = self.asks.take()
        if request_id is None:
            return
        LOG.warning("broker: a person asked for the app to restart (request %s)", request_id)
        try:
            record = self.broker.restart(request_id)
        except (OSError, ValueError, subprocess.SubprocessError):
            if self.store.failed:
                raise
            LOG.warning("broker: the restart was not begun", exc_info=True)
            record = None
        if record is None or record.restart is None or record.restart.request_id != request_id:
            self.asks.settle(request_id)
        else:
            self.restart = record.restart

    def _tell_restart(self) -> None:
        """State the steps the broker's restart has reached (the record its last `restart` or
        `reconcile` answered), each once, and end a restart that is no longer in flight (the next
        request is then a new one)."""
        restart = self.restart
        if restart is None:
            return
        self.restarts.tell(restart)
        if not restart.in_flight:
            self.asks.settle(restart.request_id)

    def _reconcile(self) -> None:
        """The boot owner's turn. No observed state is fatal: a fault is reported once per reason
        on the node feed (`app_observation_failed`, for the health judge) and in the journal, and
        observed again after OBSERVATION_BACKOFF_MS; a unit that is not the launch's is stopped
        and nothing starts in its place. Only a failed boot store exits."""
        now = self.clock()
        if now < self.observe_after:
            return
        try:
            record = self.broker.reconcile()
            if record is not None:
                self.restart = record.restart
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
        else the driver's launch record's (`AppRunKey.of_launch`); None with no launch. A record
        that cannot be read this turn is no news: the run the state already holds, so neither
        that run nor its first exit's time is lost to a glitch."""
        if run is not None:
            return run
        try:
            launch = self.driver.launched()
        except (OSError, ValueError):
            if self.store.failed:
                raise
            return self.facts.run
        return None if launch is None else AppRunKey.of_launch(launch)

    def _report_run(self, run: AppRunKey | None, launched: AppRunKey | None) -> None:
        """The launch's run state (`RunFacts`, on every feed page) and the current run's open
        files every DESCRIPTOR_SAMPLE_MS (a node-feed fact): for the health judge
        (`appliance.kernel.app_facts`)."""
        feed = self.probes.feed
        now = self.clock()
        if self.facts.state(run, launched, now):
            self.sampled_at = None
        if run is None:
            return
        if self.sampled_at is not None and now - self.sampled_at < DESCRIPTOR_SAMPLE_MS:
            return
        self.sampled_at = now
        try:
            use = descriptor_use(self.proc, run.pid, run.start_ticks)
        except OSError:
            return
        if use is not None:
            feed.append(APP_DESCRIPTORS, {"run": run.document(), "open": use.open,
                                          "soft_limit": use.soft_limit})

    def _observe(self):
        """(known, current): one `driver.current()` per turn; unknown when it cannot be read."""
        try:
            return True, self.driver.current()
        except (OSError, ValueError):
            if self.store.failed:
                raise
            return False, None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("/run/photo-wall-node/cold.json"))
    args = parser.parse_args()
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
    driver = SystemdAppProcessDriver(Path("/run/photo-wall-node-storage/app-roots"), store, **measured)
    broker = AppEffectBroker(boot_id=kernel_boot_id, offer_id=UUID(value["offer_id"]),
                            authorized_environment=environment,
                            journal=FileEffectJournal(store), driver=driver)
    feed = Feed(FEED_CAPACITY)
    probes = ProbeThread(feed)
    listener = ProbeListener(driver, Path(PROBE_SOCKET), probes=probes)
    facts = RunFacts(store)
    feeds = feed_listener(feed, facts)
    # The apps line's session: it connects on its own thread forever, so the broker never waits on
    # the bus. Both ends of a person's restart start from the journal's, so a broker that started
    # again within this boot serves no request twice.
    journalled = broker.journal.current()
    newest = None if journalled is None else journalled.restart
    asks = RestartAsks(newest)
    session = apps_session(APPS_SLICE.digest, asks)
    loop = BrokerLoop(broker=broker, store=store, driver=driver, listener=listener, probes=probes,
                      feeds=feeds, display=DisplayRuns(), facts=facts, asks=asks,
                      restarts=RestartSteps(BusRestartLine(session).state, newest))
    try:
        session.start()
        probes.start()
        if broker.journal.current() is None:
            broker.cold_start(ColdStart(UUID(value["operation_id"]), kernel_boot_id,
                                        UUID(value["offer_id"]), environment))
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
