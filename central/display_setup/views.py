"""Display setup's route shapes (decision 0041 §7; central/display_setup_routes.py). Pure.

Central states facts; the console words them (central/console/src/domain/display-setup.ts): the
status as `SetupStatus`'s fields, each step as its state and machine outcome, never a sentence.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from central.display_setup.meter_colour import luminance
from central.display_setup.model import Found, Part, StepRecord
from central.display_setup.status import SetupStatus
from contracts.meter import METER_CELLS, METER_COLUMNS, METER_ROWS, MeterReading
from contracts.models import Model

RunStateWord = Literal["running", "waiting-for-person", "done", "reverted", "stopped", "failed"]
CardCell = Annotated[int, Field(ge=0, lt=METER_CELLS)]


class MeterView(Model):
    """The newest meter reading, for the card tap: each cell's brightness as a share of the
    brightest (None: clipped), by rows from the top left."""
    device_id: str
    recorded_at: float
    camera: str
    columns: int = METER_COLUMNS
    rows: int = METER_ROWS
    cells: tuple[float | None, ...]
    colorimeter: bool


class StepView(Model):
    step: str
    state: str
    outcome: str | None
    numbers: dict[str, float]


class RunView(Model):
    run_id: UUID
    state: RunStateWord
    steps: tuple[StepView, ...]
    failure: str | None
    started_at: float
    ended_at: float | None
    card_cells: tuple[int, ...]
    session_id: UUID


class FoundView(Model):
    part: str
    how: str
    against: str
    spread: float | None
    at: float
    note: str | None


class SetupStatusView(Model):
    how: Literal["not-set-up", "by-eye", "measured", "colorimeter"]
    display_corrected: bool | None
    exact_colour: bool
    lamps_learned: int
    lamps_after_dark: int
    additivity_off: bool
    daylight: Literal["none", "learning", "learned"]
    set_at: float | None


class DisplaySetupView(Model):
    """GET /v1/operator/frames/{frame_id}/display-setup."""
    frame_id: str
    display_id: UUID | None
    meter: MeterView | None
    run: RunView | None
    status: SetupStatusView
    found: tuple[FoundView, ...]


class RunRequest(Model):
    """POST /v1/operator/frames/{frame_id}/display-setup/runs: start a run in the Frame's live
    picture session, with the grey card's cells on the meter's picture."""
    session_id: UUID
    card_cells: Annotated[tuple[CardCell, ...], Field(min_length=1, max_length=METER_CELLS)]


class RunStarted(Model):
    run_id: UUID


class KeepRequest(Model):
    """POST /v1/operator/display-setup/runs/{run_id}/keep, after the picture's Done: the person
    judged the shadows (the gamma slider) during Check."""
    shadows_judged: bool = True


class ByEyeRequest(Model):
    """POST /v1/operator/frames/{frame_id}/display-setup/by-eye, after the by-eye pass's Done: the
    parts the person set by eye."""
    parts: Annotated[tuple[Literal["display", "signal-range", "shadows", "white"], ...],
                     Field(min_length=1, max_length=4)]


def meter_view(device_id: str, recorded_at: float, reading: MeterReading) -> MeterView:
    values = [luminance(reading, index) for index in range(METER_CELLS)]
    top = max((v for v in values if v is not None), default=0.0)
    return MeterView(device_id=device_id, recorded_at=recorded_at, camera=reading.camera,
                     cells=tuple(None if v is None else (0.0 if top <= 0 else round(max(0.0, v) / top, 4))
                                 for v in values),
                     colorimeter=reading.colorimeter is not None)


def step_view(record: StepRecord) -> StepView:
    return StepView(step=record.step.value, state=record.state.value, outcome=record.outcome,
                    numbers=dict(record.numbers))


def found_views(found: Mapping[str, Found]) -> tuple[FoundView, ...]:
    order = {part.value: index for index, part in enumerate(Part)}
    return tuple(FoundView(part=part, how=record.how.value, against=record.against.value, spread=record.spread,
                           at=record.at, note=record.note)
                 for part, record in sorted(found.items(), key=lambda item: (order.get(item[0], len(order)), item[0])))


def status_view(status: SetupStatus) -> SetupStatusView:
    return SetupStatusView(how=status.how, display_corrected=status.display_corrected,
                           exact_colour=status.exact_colour, lamps_learned=status.lamps_learned,
                           lamps_after_dark=status.lamps_after_dark, additivity_off=status.additivity_off,
                           daylight=status.daylight, set_at=status.set_at)


def run_view(run_id: UUID, state: str, steps: Sequence[StepRecord], failure: str | None, started_at: float,
             ended_at: float | None, card_cells: Sequence[int], session_id: UUID) -> RunView:
    return RunView(run_id=run_id, state=state, steps=tuple(step_view(step) for step in steps),  # type: ignore[arg-type]
                   failure=failure, started_at=started_at, ended_at=ended_at, card_cells=tuple(card_cells),
                   session_id=session_id)
