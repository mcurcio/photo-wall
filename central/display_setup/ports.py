"""What a setup run needs from the world (decision 0041). Pure: protocols only.

Every wait is the port's: a port returns when what it was asked is true (the Pi presented the
pattern, Home Assistant states the lamp's level, the meter read after a time) or raises
`PortTimeout`; the run never sleeps on its own except through `Clock.sleep`.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from contracts.display_correction import DisplayCorrection
from contracts.meter import MeterReading
from contracts.node_picture import DisplayLight, SignalRange, WriteResult
from contracts.tuning import Level, TestPattern


class PortTimeout(Exception):
    """A port waited past its bound (the Pi did not present, a lamp did not reach its level, the
    meter stated nothing new)."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        self.what = what


class RunStopped(Exception):
    """The person stopped the run, or its picture session ended."""


@dataclass(frozen=True)
class Offered:
    """A setting the display offers: its code and its largest value."""
    code: str
    maximum: int
    value: int | None


class Picture(Protocol):
    """The Display's live picture session, as the run drives it."""

    def offered(self) -> Mapping[str, Offered]:
        """The display's offered level settings by VCP code (only the picture list's)."""

    def show(self, pattern: TestPattern | None, level: Level | None = None) -> float:
        """Ask the pattern and return Central's time when the Pi reported it presented."""

    def set_hardware(self, code: str, value: int) -> WriteResult:
        """Write one display setting and return the Pi's judgement by read-back."""

    def set_signal_range(self, signal_range: SignalRange) -> None:
        """Set the signal range and return once the Pi answered it."""

    def set_correction(self, correction: DisplayCorrection) -> None:
        """Set the correction and return once the Player presented it."""

    def set_light(self, light: DisplayLight) -> None:
        """Set the Display's light (matched lux, panel black)."""

    def still_live(self) -> bool:
        """The session is still open (else the run stops)."""


class Meter(Protocol):
    def read_after(self, at: float) -> MeterReading:
        """The first reading taken after `at` (Central's clock), waiting for it."""

    def present(self) -> bool:
        """A meter is stating readings now."""


class Lamps(Protocol):
    def lights(self) -> tuple[str, ...]:
        """The room lights the run may step: lights a source reports and can set (Home Assistant)."""

    def ask(self, levels: Mapping[str, float]) -> None:
        """Set every named light to its percent (0: off) and return once each is stated there."""

    def release(self) -> None:
        """End the asks: every light goes back to what it was before the run."""


class Sky(Protocol):
    def sun(self, at: float) -> tuple[float, float] | None:
        """(elevation, azimuth) in degrees at `at`, from the house's place; None while the house
        has no place (Settings › House), so no daylight is learned."""

    def cloud(self) -> float | None:
        """The weather's cloud cover now (0..1), None with no weather entity."""


class Clock(Protocol):
    def now(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...
