"""All off, All on and Resume schedule pressed on this Pi's own page (decision 0061): the newest press, kept
until Central has taken it up, and laid over the power setup the Pi carries out.

Rules this module owns (one home each):
- **Whose word stands:** Central's setup, with the newest press in front of it (rules/power_press.py
  `with_press`), until Central names that press as taken (`terms`). Central put its own word in order with it
  first, so nothing changes on the wall when the press goes.
- **When the Pi takes one:** once it holds a setup and Central said how a press works, and a Frame is placed
  here. Otherwise it says why not.
- **A clock not known to be right:** All off and All on hold at once, and stand until Central says when they
  end. Resume schedule needs the time of day, so the Pi goes on as it was until its clock is right or Central
  takes it up, whichever is first.
- **A Central whose terms this release cannot read** (a newer one): its setup stands alone, because whether it
  took the press cannot be known. The press stays stated, for it to take up.
- **Kept:** in the controller's preserved runtime directory, so it outlives the display program, not a restart
  of the Pi (its setup does not either).
"""
from __future__ import annotations

import logging
import os
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Final, Protocol

from appliance.display_host.output_power import Clock
from contracts.node_output import Power
from contracts.node_power import PowerSetup
from contracts.node_press import (
    PowerPress,
    PressOutcome,
    PressTerms,
    decode_stated_press,
    encode_stated_press,
)
from rules.power_press import press_of, with_press

log = logging.getLogger(__name__)

PRESS_FILE: Final = "press.json"


class PressedPower(Protocol):
    """What carries the times out (output_power.OutputPowerController)."""

    def setup(self, setup: PowerSetup | None, *, pressed: bool = False) -> None: ...

    def placed_frames(self) -> frozenset[str]: ...


class PressStore(Protocol):
    def last(self) -> PowerPress | None: ...

    def record(self, press: PowerPress | None) -> None: ...


class FilePressStore:
    """`PressStore` as one small file in `directory`, the wire's own value. One that does not read is none; a
    failed write is logged."""

    def __init__(self, directory: Path) -> None:
        self._path = directory / PRESS_FILE

    def last(self) -> PowerPress | None:
        try:
            return decode_stated_press(self._path.read_bytes())
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            log.warning("press: what was kept does not read; starting without it", exc_info=True)
            return None

    def record(self, press: PowerPress | None) -> None:
        partial = self._path.with_suffix(".partial")
        try:
            if press is None:
                self._path.unlink(missing_ok=True)
                return
            partial.write_bytes(encode_stated_press(press))
            os.replace(partial, self._path)
        except OSError:
            log.warning("press: could not keep it", exc_info=True)


class Presses:
    """Central's setup and terms, and the newest press, to the power controller. Thread-safe; blocks for a
    small file at most."""

    def __init__(self, power: PressedPower, clock: Clock, store: PressStore,
                 state: Callable[[PowerPress | None], None]) -> None:
        """`state`: where the press Central has not taken up is stated (null: none)."""
        self._power, self._clock, self._store, self._state = power, clock, store, state
        self._lock = threading.Lock()
        self._setup: PowerSetup | None = None
        self._terms: PressTerms | None = None
        self._unreadable = False
        self._press = store.last()

    def setup(self, setup: PowerSetup | None) -> None:
        """The setup Central asks for (None: one this Pi cannot read)."""
        with self._lock:
            self._setup = setup
            self._carry_out()

    def terms(self, terms: PressTerms | None) -> None:
        """What Central says of presses (None: what it says cannot be read, so none is taken)."""
        with self._lock:
            self._terms, self._unreadable = terms, terms is None
            if terms is None:
                self._carry_out()
                return
            if self._press is not None and self._press.press_id == terms.taken:
                self._keep(None)
            else:
                self._state(self._press)
                self._carry_out()

    def press(self, power: Power | None) -> PressOutcome:
        """A person pressed All on, All off, or Resume schedule (None)."""
        with self._lock:
            if self._setup is None or self._terms is None:
                return PressOutcome.NOT_READY
            frames = self._power.placed_frames()
            if not frames:
                return PressOutcome.NO_FRAMES
            now = self._clock.time() if self._clock.time_known() else None
            self._keep(press_of(uuid.uuid4(), power, self._setup, self._terms.hold_lasts, frames, now))
            return PressOutcome.TAKEN

    def _keep(self, press: PowerPress | None) -> None:
        """Under the lock."""
        self._press = press
        self._store.record(press)
        self._state(press)
        self._carry_out()

    def _carry_out(self) -> None:
        """Under the lock."""
        press = None if self._unreadable else self._press
        self._power.setup(None if self._setup is None else with_press(self._setup, press),
                          pressed=press is not None and press.power is not None)


__all__ = ["FilePressStore", "PressStore", "Presses"]
