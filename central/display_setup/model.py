"""Display setup's vocabulary (decision 0041). Pure.

A **part** is one thing about a Display that a run, a person or a default set: the display's own
settings, its signal range, its white, its tone, the person's shadows, its colour, each lamp, the
daylight. Each part has one **Found** record: how it was set, against what, its own spread, the run
that set it and when. The status line reads these alone (`status`).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final
from uuid import UUID

Xyz = tuple[float, float, float]
Rgb = tuple[float, float, float]

LAMP_PART_PREFIX: Final = "lamp:"          # a lamp's part is "lamp:<room light id>"
ASK_LEVELS: Final = (0, 25, 50, 75, 100)   # a lamp's steps, percent (0 is off)


class Part(StrEnum):
    """The parts of a Display that carry a Found record (a lamp's is `lamp_part(light_id)`)."""
    DISPLAY = "display"            # the display's own contrast, brightness and gains
    SIGNAL_RANGE = "signal-range"
    WHITE = "white"
    TONE = "tone"
    SHADOWS = "shadows"            # the person's gamma
    COLOUR = "colour"              # the colour matrix
    DAYLIGHT = "daylight"
    ROOM = "room"                  # the lamps together: the additivity check


def lamp_part(light_id: str) -> str:
    """The part name of a room light's lamp table."""
    return LAMP_PART_PREFIX + light_id


class How(StrEnum):
    """How a part was set."""
    DEFAULT = "default"            # never set: as shipped
    BY_EYE = "by-eye"              # a person judged it (the by-eye pass, a hand edit in All settings)
    MEASURED = "measured"          # the meter (camera) measured it
    COLORIMETER = "colorimeter"    # Exact colour
    TYPED = "typed"                # a person typed a number (a lamp's lux, by hand)
    LEARNING = "learning"          # a model still gathering samples (daylight)


class Against(StrEnum):
    """What a part was set against: an absolute reference, never another Display (owner,
    2026-12-16: "I don't like the idea of "matching displays to displays"")."""
    NOTHING = "nothing"
    GREY_CARD = "grey-card"
    COLORIMETER = "colorimeter"
    PERSON = "person"
    SKY = "sky"                    # daylight: the clear-sky model


@dataclass(frozen=True)
class Found:
    """How one part was set. `spread`: the part's own uncertainty in its own unit (tone and white: the
    largest residual share; a lamp: its bracket's share of its own light; daylight: stops; None when
    not measured). `run`: the setup run that set it (None: not a run). `at`: when, Central's clock.
    `note`: a short machine word the status may use ("no-correction", "check-after-dark",
    "additivity-off"), never prose."""
    how: How
    against: Against
    spread: float | None
    run: UUID | None
    at: float
    note: str | None = None


DEFAULT_FOUND: Final = Found(How.DEFAULT, Against.NOTHING, None, None, 0.0)


class Step(StrEnum):
    """A setup run's steps, in order (decision 0041 §7)."""
    STEADY = "steady"              # the room and the display hold still
    LOCATE = "locate"              # which cells are the screen; the grey card's cells known
    SIGNAL_RANGE = "signal-range"
    DISPLAY = "display"            # contrast, brightness, gains over DDC/CI
    LAMPS = "lamps"
    ADDITIVITY = "additivity"
    TONE = "tone"                  # the software for what is left
    COLOUR = "colour"              # only with a colorimeter
    DAYLIGHT = "daylight"
    SHADOWS = "shadows"            # the person's
    CHECK = "check"                # the person's before and after


class StepState(StrEnum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"            # not needed or not possible (no meter, no colorimeter, no lamps)
    FAILED = "failed"


class RunState(StrEnum):
    RUNNING = "running"
    WAITING_FOR_PERSON = "waiting-for-person"   # the measured steps are done: Shadows and Check
    DONE = "done"
    STOPPED = "stopped"            # a person stopped it, or the session ended
    FAILED = "failed"


@dataclass(frozen=True)
class StepRecord:
    """One step of a run as it stands: its state, a machine word for what happened (`outcome`, e.g.
    "no-correction", "not-offered", "unsteady") and its numbers (each step's own, for Details)."""
    step: Step
    state: StepState
    outcome: str | None = None
    numbers: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class LampTable:
    """One lamp as learned at one place (the grey card beside a Frame): its light on the card at
    each ask level (XYZ, the meter's units), its glare on the screen showing black at full (Y, the
    meter's units), and the spread of its bracket (share of its own light at full). Light adds:
    any combination is the sum of the tables (`lamps.predicted`)."""
    light_id: str
    levels: tuple[int, ...]             # ASK_LEVELS the table holds, ascending, 0 first
    card: tuple[Xyz, ...]               # the lamp's own light on the card at each level (0 at level 0)
    glare: float                        # Y on the screen's black at full, per unit of card Y at full
    spread: float

    def share(self, percent: float) -> float:
        """The lamp's light at `percent` as a share of its light at full (Y), linear between the
        table's levels: the response the room-lights document applies in place of the linear dimmer."""
        full = self.card[-1][1]
        if full <= 0:
            return 0.0
        percent = min(100.0, max(0.0, percent))
        for (low, y_low), (high, y_high) in zip(zip(self.levels, (c[1] for c in self.card), strict=True),
                                                zip(self.levels[1:], (c[1] for c in self.card[1:]), strict=True),
                                                strict=False):
            if low <= percent <= high:
                t = 0.0 if high == low else (percent - low) / (high - low)
                return (y_low + (y_high - y_low) * t) / full
        return 1.0

    @property
    def full(self) -> Xyz:
        return self.card[-1]


@dataclass(frozen=True)
class DaylightSample:
    """The light on the grey card with every lamp off: when (Central's clock), its XYZ in the
    meter's units, the sun's place then (degrees), and the cloud cover the weather stated (0..1,
    None: no weather)."""
    at: float
    card: Xyz
    elevation: float
    azimuth: float
    cloud: float | None


# ---- Plain JSON (the store's columns; Central's own, never a wire to a Pi) ----

def lamp_json(table: LampTable) -> dict[str, Any]:
    return {"levels": list(table.levels), "card": [list(xyz) for xyz in table.card], "glare": table.glare,
            "spread": table.spread}


def lamp_of(light_id: str, value: Mapping[str, Any]) -> LampTable:
    return LampTable(light_id=light_id, levels=tuple(int(level) for level in value["levels"]),
                     card=tuple((float(x), float(y), float(z)) for x, y, z in value["card"]),
                     glare=float(value["glare"]), spread=float(value["spread"]))


def sample_json(sample: DaylightSample) -> dict[str, Any]:
    return {"at": sample.at, "card": list(sample.card), "elevation": sample.elevation, "azimuth": sample.azimuth,
            "cloud": sample.cloud}


def sample_of(value: Mapping[str, Any]) -> DaylightSample:
    x, y, z = value["card"]
    cloud = value.get("cloud")
    return DaylightSample(at=float(value["at"]), card=(float(x), float(y), float(z)),
                          elevation=float(value["elevation"]), azimuth=float(value["azimuth"]),
                          cloud=None if cloud is None else float(cloud))


def step_json(record: StepRecord) -> dict[str, Any]:
    return {"step": record.step.value, "state": record.state.value, "outcome": record.outcome,
            "numbers": dict(record.numbers)}


def step_of(value: Mapping[str, Any]) -> StepRecord:
    return StepRecord(step=Step(value["step"]), state=StepState(value["state"]), outcome=value.get("outcome"),
                      numbers={str(k): float(v) for k, v in (value.get("numbers") or {}).items()})


def found_json(found: Found) -> dict[str, Any]:
    return {"how": found.how.value, "against": found.against.value, "spread": found.spread,
            "run": None if found.run is None else str(found.run), "at": found.at, "note": found.note}


def found_of(value: Mapping[str, Any]) -> Found:
    run = value.get("run")
    spread = value.get("spread")
    return Found(how=How(value["how"]), against=Against(value["against"]),
                 spread=None if spread is None else float(spread), run=None if run is None else UUID(str(run)),
                 at=float(value["at"]), note=value.get("note"))
