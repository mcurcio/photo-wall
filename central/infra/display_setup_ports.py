"""Display setup's ports over the live system (central/display_setup/ports.py; decision 0041 §7), and
the runner that drives one run in a thread of Central's web process.

- `SessionPicture`: the Frame's live picture session, through the same commands the Picture tab's
  routes call (`PgPictureSessions`); every edit waits until the Pi reports it presented.
- `NodeMeter`: the newest meter reading a Node states on its host line (contracts/meter.py), read
  from the web process's own copy of what Nodes state (decision 0042; the run's thread carries the
  starting request's context, so it reads the same copy).
- `HomeAssistantLamps`: the room lights Home Assistant reports, asked through Central's `lamp-asks`
  hub state (Galleria sets them, custom_components/galleria/lamps.py) and waited on through the
  state Home Assistant then reports; the asks are put again every LAMP_REFRESH_SECONDS while held.
- `HouseSky`: the sun from the house's place (Settings › House); no weather source yet, so cloud is
  None and the daylight estimate carries its wider spread (daylight.py).
- `StoppableClock`: Central's clock, whose sleep ends early with RunStopped when the run is stopped.
- `DisplaySetupRunner`: opens a run (`PgDisplaySetup.open_run`), runs `SetupRun` in a thread and
  writes its progress; Stop sets its event. A run lives in this process: one left open when Central
  stops is failed at the next start (`PgDisplaySetup.fail_orphans`).
"""
from __future__ import annotations

import contextvars
import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Final
from uuid import UUID

from central.actor import Actor
from central.db import Database
from central.display_setup.daylight import sun_position
from central.display_setup.ports import Offered, PortTimeout, RunStopped
from central.display_setup.run import RunResult, RunStart, SetupRun
from central.displays.picture import PictureRefused, PictureStatus, TestPatternState
from central.displays.ports import DisplayRefused
from central.displays.views import (
    CorrectionEdit,
    FramePictureView,
    HardwareEdit,
    LightEdit,
    SignalRangeEdit,
    TestPatternEdit,
)
from central.infra.display_setup_store import PgDisplaySetup, newest_meter_in
from central.infra.display_store import PgPictureSessions
from central.infra.house_store import house_time_in
from central.infra.room_light_rows import lights_in
from central.infra.room_light_store import facts_in
from central.room_light.model import ReportedLight
from contracts.display_correction import DisplayCorrection, correction_wire
from contracts.meter import MeterReading
from contracts.node_picture import DisplayLight, SignalRange, WriteResult
from contracts.tuning import Level, TestPattern

log = logging.getLogger(__name__)

POLL_SECONDS: Final = 0.25
PRESENT_SECONDS: Final = 20.0          # a picture edit presented by the Pi within this
METER_SECONDS: Final = 45.0            # a new meter reading within this (the Pi puts one at least every 30 s)
METER_FRESH_SECONDS: Final = 90.0      # a meter counts as present while its newest reading is this recent
LAMP_SECONDS: Final = 30.0             # Home Assistant states a lamp's asked level within this
LAMP_TOLERANCE: Final = 0.03           # a stated brightness this close to the ask is the ask
LAMP_REFRESH_SECONDS: Final = 30.0


class StoppableClock:
    def __init__(self, stop: threading.Event) -> None:
        self._stop = stop

    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        if self._stop.wait(seconds):
            raise RunStopped


def _wait[T](until: Callable[[], T | None], seconds: float, what: str, clock: StoppableClock) -> T:
    deadline = time.monotonic() + seconds
    while True:
        value = until()
        if value is not None:
            return value
        if time.monotonic() >= deadline:
            raise PortTimeout(what)
        clock.sleep(POLL_SECONDS)


class SessionPicture:
    """display_setup.ports.Picture over one live picture session."""

    def __init__(self, pictures: PgPictureSessions, frame_id: str, session_id: UUID, by: Actor,
                 clock: StoppableClock) -> None:
        self._pictures = pictures
        self._frame_id = frame_id
        self._session_id = session_id
        self._by = by
        self._clock = clock

    def _view(self) -> FramePictureView:
        return self._pictures.frame_picture(self._frame_id)

    def _sequence(self) -> int:
        session = self._view().session
        if session is None or session.session_id != self._session_id:
            raise RunStopped
        return session.sequence

    def _edit(self, send: Callable[[int], object]) -> None:
        for attempt in range(2):
            try:
                send(self._sequence())
                return
            except DisplayRefused:
                raise RunStopped from None
            except PictureRefused as refused:
                if refused.code == "session_ended":
                    raise RunStopped from None
                if refused.code != "stale_sequence" or attempt:
                    raise ValueError(f"picture_{refused.code}") from None

    def _presented(self) -> None:
        _wait(lambda: True if self._view().status is PictureStatus.SHOWN else None, PRESENT_SECONDS, "picture",
              self._clock)

    def offered(self) -> Mapping[str, Offered]:
        found = {}
        for row in self._view().hardware:
            if row.offered is not None and row.offered.range.maximum is not None:
                found[row.code] = Offered(row.code, row.offered.range.maximum, row.offered.current)
        return found

    def show(self, pattern: TestPattern | None, level: Level | None = None) -> float:
        self._edit(lambda sequence: self._pictures.edit_test_pattern(
            self._session_id, TestPatternEdit(test_pattern=pattern, expected_sequence=sequence, level=level),
            by=self._by))
        if pattern is not None:
            def shown() -> bool | None:
                view = self._view().test_pattern
                return True if view is not None and view.state is TestPatternState.SHOWN else None
            _wait(shown, PRESENT_SECONDS, "pattern", self._clock)
        return self._clock.now()

    def set_hardware(self, code: str, value: int) -> WriteResult:
        self._edit(lambda sequence: self._pictures.edit_hardware(
            self._session_id, HardwareEdit(code=code, value=value, expected_sequence=sequence), by=self._by))
        self._presented()
        row = next((row for row in self._view().hardware if row.code == code), None)
        return WriteResult.NO_ANSWER if row is None or row.result is None else row.result.result

    def set_signal_range(self, signal_range: SignalRange) -> None:
        self._edit(lambda sequence: self._pictures.edit_signal_range(
            self._session_id, SignalRangeEdit(signal_range=signal_range, expected_sequence=sequence), by=self._by))
        self._presented()

    def set_correction(self, correction: DisplayCorrection) -> None:
        wire = correction_wire(correction)
        self._edit(lambda sequence: self._pictures.edit_correction(
            self._session_id, CorrectionEdit(tone=tuple(tuple(c) for c in wire["tone"]), matrix=tuple(wire["matrix"]),
                                             expected_sequence=sequence), by=self._by))
        self._presented()

    def set_light(self, light: DisplayLight) -> None:
        self._edit(lambda sequence: self._pictures.edit_light(
            self._session_id, LightEdit(matched_lux=light.matched_lux, black=light.black, expected_sequence=sequence),
            by=self._by))
        self._presented()

    def still_live(self) -> bool:
        session = self._view().session
        return session is not None and session.session_id == self._session_id


class NodeMeter:
    """display_setup.ports.Meter: the newest reading any Node with a camera states."""

    def __init__(self, db: Database, clock: StoppableClock) -> None:
        self._db = db
        self._clock = clock

    def _newest(self) -> tuple[str, float, MeterReading] | None:
        with self._db.read_snapshot() as conn:
            return newest_meter_in(conn)

    def read_after(self, at: float) -> MeterReading:
        def after() -> MeterReading | None:
            newest = self._newest()
            return newest[2] if newest is not None and newest[1] > at else None
        return _wait(after, METER_SECONDS, "meter", self._clock)

    def present(self) -> bool:
        newest = self._newest()
        return newest is not None and self._clock.now() - newest[1] < METER_FRESH_SECONDS


class HomeAssistantLamps:
    """display_setup.ports.Lamps over Home Assistant's room lights (module rules)."""

    def __init__(self, db: Database, store: PgDisplaySetup, run_id: UUID, clock: StoppableClock, *,
                 source: str) -> None:
        self._db = db
        self._source = source
        self._store = store
        self._run_id = run_id
        self._clock = clock
        self._held: dict[str, float] | None = None
        self._lock = threading.Lock()
        self._refresher: threading.Thread | None = None

    def _entities(self) -> dict[str, str]:
        """Room light id -> Home Assistant entity, for each light Home Assistant reports and sets."""
        with self._db.read_snapshot() as conn:
            lights = lights_in(conn)
        return {light_id: light.reporter.address for light_id, light in lights.items()
                if isinstance(light, ReportedLight) and light.reporter.source == self._source
                and light.reporter.address.split(".", 1)[0] in ("light", "switch")}

    def lights(self) -> tuple[str, ...]:
        return tuple(self._entities())

    def ask(self, levels: Mapping[str, float]) -> None:
        entities = self._entities()
        asked = {entities[light]: level for light, level in levels.items() if light in entities}
        with self._lock:
            self._held = asked
        self._store.set_lamp_asks(self._run_id, asked)
        self._keep_refreshing()

        def stated() -> bool | None:
            with self._db.read_snapshot() as conn:
                facts = facts_in(conn).lights
            for reference, light_facts in facts.items():
                if reference.source != self._source or reference.address not in asked:
                    continue
                if light_facts.state is None:
                    return None
                level = asked[reference.address]
                state = light_facts.state.value
                if level <= 0:
                    if state.on:
                        return None
                elif not state.on or abs(state.brightness - level / 100) > LAMP_TOLERANCE:
                    return None
            return True
        _wait(stated, LAMP_SECONDS, "lamps", self._clock)

    def _keep_refreshing(self) -> None:
        if self._refresher is not None:
            return

        def refresh() -> None:
            while True:
                time.sleep(LAMP_REFRESH_SECONDS)
                with self._lock:
                    held = self._held
                if held is None:
                    return
                try:
                    self._store.set_lamp_asks(self._run_id, held)
                except Exception:   # the next refresh tries again
                    log.exception("lamp asks not put again: run %s", self._run_id)
        self._refresher = threading.Thread(target=refresh, name=f"lamp-asks {self._run_id}", daemon=True)
        self._refresher.start()

    def release(self) -> None:
        with self._lock:
            self._held = None
        self._refresher = None
        self._store.set_lamp_asks(self._run_id, None)


class HouseSky:
    """display_setup.ports.Sky: the sun from the house's place; no weather source (cloud None)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def sun(self, at: float) -> tuple[float, float] | None:
        with self._db.read_snapshot() as conn:
            place = house_time_in(conn).place
        return None if place is None else sun_position(place.latitude, place.longitude, at)

    def cloud(self) -> float | None:
        return None


class DisplaySetupRunner:
    """Starts and stops runs (module rules). One thread per run."""

    def __init__(self, db: Database, pictures: PgPictureSessions, store: PgDisplaySetup, *, lamps_source: str) -> None:
        """`lamps_source`: the room-light references' source the lamps are asked through (Home
        Assistant's, handed in by the composition root)."""
        self._db = db
        self._lamps_source = lamps_source
        self._pictures = pictures
        self._store = store
        self._stops: dict[UUID, threading.Event] = {}
        self._lock = threading.Lock()

    def start(self, frame_id: str, session_id: UUID, card_cells: Sequence[int], *, by: Actor) -> UUID:
        """Open a run and start it. DisplayRefused as `PgDisplaySetup.open_run`."""
        opened = self._store.open_run(frame_id, session_id, card_cells, by=by)
        stop = threading.Event()
        clock = StoppableClock(stop)
        start = RunStart(run_id=opened.run_id, card_cells=frozenset(card_cells),
                         daylight_before=opened.daylight_before, display_model=opened.display_model,
                         camera_correction=opened.camera_correction)
        run = SetupRun(start, picture=SessionPicture(self._pictures, frame_id, session_id, by, clock),
                       meter=NodeMeter(self._db, clock),
                       lamps=HomeAssistantLamps(self._db, self._store, opened.run_id, clock,
                                                 source=self._lamps_source),
                       sky=HouseSky(self._db), clock=clock, progress=self._progress(opened.run_id))
        with self._lock:
            self._stops[opened.run_id] = stop
        # The request's context goes with the run: it names the process's copy of what Nodes state
        # (central/infra/node_link_latest.py `read_from`), which a new thread would not otherwise see.
        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(self._run, opened.run_id, run),
                         name=f"display-setup {opened.run_id}", daemon=True).start()
        return opened.run_id

    def _progress(self, run_id: UUID) -> Callable[[RunResult], None]:
        def write(result: RunResult) -> None:
            try:
                self._store.progress(run_id, result)
            except Exception:   # progress is shown, not load-bearing: the run goes on
                log.exception("display setup progress not written: run %s", run_id)
        return write

    def _run(self, run_id: UUID, run: SetupRun) -> None:
        try:
            run.run()
        except Exception as error:
            log.exception("display setup run %s failed", run_id)
            self._store.end(run_id, "failed", type(error).__name__)
        finally:
            with self._lock:
                self._stops.pop(run_id, None)

    def stop(self, run_id: UUID) -> None:
        """Stop the run: its thread ends at its next wait; a run not in this process is ended here."""
        with self._lock:
            stop = self._stops.get(run_id)
        if stop is not None:
            stop.set()
        else:
            self._store.end(run_id, "stopped")


__all__ = ["DisplaySetupRunner", "HomeAssistantLamps", "HouseSky", "NodeMeter", "SessionPicture",
           "StoppableClock"]
