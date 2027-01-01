"""The pad: two buttons, Brighter and Dimmer, until the screen matches (decision 0048 §5). Pure.

An adaptive staircase, as vision tests use: the step starts large and halves each time the person
changes direction. It ends by itself after two turns at the smallest step and keeps the middle of
those two turns (geometric: the eye judges ratios). Stopping on arrival, as a "Same" button would,
lands 3 to 17 % short; "Close enough" is there for a person who has had enough (decision 0066), and a match ended
so while the steps were still large is kept as a rough one. More than ROUGH_PRESSES means the match was hard to judge.
"""
from __future__ import annotations

import math
from enum import StrEnum
from typing import Final

from contracts.models import Model

FIRST_STEP: Final = 0.40
LAST_STEP: Final = 0.05
GREY_FIRST_STEP: Final = 0.20           # a square inside its pattern: closer from the start
GREY_LAST_STEP: Final = 0.025
TURNS_TO_END: Final = 2
ROUGH_PRESSES: Final = 17
ANEW_STEP: Final = 0.20                 # what it looks like changed a little: back to the card in a few presses


class Closeness(StrEnum):
    CLOSE = "close"
    ROUGH = "rough"
    BEYOND = "beyond"           # brighter than the screen can go: the card won at full white


class Pad(Model):
    """`value`: the light asked of the screen, a share of `top` or less (its own unit); `turns`: the
    values it was turned back at, at the smallest step."""
    value: float
    top: float                  # the brightest the screen can show, in the same unit
    bottom: float = 0.0         # the darkest
    step: float = FIRST_STEP
    last_step: float = LAST_STEP
    direction: int = 0          # 1 brighter, -1 dimmer, 0 not yet pressed
    turns: tuple[float, ...] = ()
    presses: int = 0
    kept: float | None = None   # set when the pad has ended
    closeness: Closeness | None = None

    @property
    def done(self) -> bool:
        return self.kept is not None

    @property
    def narrowed(self) -> float:
        """How far it has closed in: 0 at the first step, 1 at its end."""
        if self.done:
            return 1.0
        first = GREY_FIRST_STEP if self.last_step == GREY_LAST_STEP else FIRST_STEP
        halvings = math.log2(first / self.last_step)
        return max(0.0, (math.log2(first / self.step) + len(self.turns)) / (halvings + TURNS_TO_END))


def opened(expected: float, top: float, *, bottom: float = 0.0, start: float = 0.4) -> Pad:
    """A pad that starts at `start` of what is expected, so the first press is a clear one."""
    return Pad(value=min(top, max(expected * start, bottom, top * 1e-4)), top=top, bottom=bottom)


def opened_grey(expected: float) -> Pad:
    """A square inside a pattern, one press's worth under what the curve so far says."""
    return Pad(value=min(1.0, expected / (1 + GREY_FIRST_STEP)), top=1.0, step=GREY_FIRST_STEP,
               last_step=GREY_LAST_STEP)


def pressed(pad: Pad, *, brighter: bool) -> Pad:
    """The pad after one press (unchanged once ended)."""
    if pad.done:
        return pad
    direction = 1 if brighter else -1
    presses = pad.presses + 1
    step, turns = pad.step, pad.turns
    if pad.direction and direction != pad.direction:
        if step <= pad.last_step * 1.001:
            turns = (*turns, pad.value)
        step = max(pad.last_step, step / 2)
    if len(turns) >= TURNS_TO_END:
        rough = presses > ROUGH_PRESSES
        return pad.model_copy(update={
            "presses": presses, "turns": turns, "kept": math.prod(turns[-TURNS_TO_END:]) ** (1 / TURNS_TO_END),
            "closeness": Closeness.ROUGH if rough else Closeness.CLOSE})
    if brighter and pad.value >= pad.top:
        return pad.model_copy(update={"presses": presses, "kept": pad.top, "closeness": Closeness.BEYOND})
    if not brighter and pad.value <= pad.bottom:        # the card is darker than the screen's own black
        return pad.model_copy(update={"presses": presses, "kept": pad.bottom, "closeness": Closeness.ROUGH})
    value = min(pad.top, pad.value * (1 + step) if brighter else max(pad.bottom, pad.value / (1 + step)))
    return pad.model_copy(update={"value": value, "step": step, "direction": direction, "turns": turns,
                                  "presses": presses})


def anew(pad: Pad) -> Pad:
    """The card's light changed under it: it closes in again from where it stands, and no turn made before counts."""
    return pad if pad.done else pad.model_copy(update={"step": max(pad.step, ANEW_STEP), "direction": 0, "turns": (), "presses": 0})


def enough(pad: Pad) -> Pad:
    """"Close enough": kept where it is, rough unless it had nearly closed in."""
    return pad if pad.done else pad.model_copy(update={
        "kept": pad.value, "closeness": Closeness.CLOSE if pad.step <= 2 * pad.last_step * 1.001 else Closeness.ROUGH})


def gone(pad: Pad) -> Pad:
    """A square that can't be seen any more: kept where it is."""
    return pad if pad.done else pad.model_copy(update={"kept": pad.value, "closeness": Closeness.CLOSE})


__all__ = ["Closeness", "Pad", "anew", "enough", "gone", "opened", "opened_grey", "pressed"]
