"""A lamp learned alone, and any combination predicted (decision 0041 §4). Pure.

A lamp is stepped through ASK_LEVELS between two readings with every lamp off (the off-on-off
bracket). Daylight drifting during the bracket is cancelled by taking off, at each step's time, the
straight line between the two off readings (`bracketed`). The lamp's table is what is left at each
level, never falling. Its **spread** is the two off readings' difference as a share of the lamp's own
light at full: a lamp much dimmer than the drifting daylight around it has a large spread, and past
AFTER_DARK_SPREAD it is measured again after dark (`needs_dark`).

Light adds in XYZ (the validation: any combination of six lamps within 0.55 % median of the sum at
night): `predicted` sums the tables at their levels. The run checks it on random combinations
(`additivity_error`); past ADDITIVITY_LIMIT the status says so.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from central.display_setup.model import ASK_LEVELS, LampTable, Xyz

AFTER_DARK_SPREAD: Final = 0.05
ADDITIVITY_LIMIT: Final = 0.03
ADDITIVITY_CHECKS: Final = 2
SUN_DARK_ELEVATION: Final = -6.0      # civil dusk: daylight no longer matters


@dataclass(frozen=True)
class StepReading:
    """One step of a bracket: the level asked, when the reading was taken, the card's XYZ and the
    screen's black (Y) then."""
    level: int
    at: float
    card: Xyz
    glare: float


def _between(a: Xyz, b: Xyz, t: float) -> Xyz:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def bracketed(light_id: str, off_before: StepReading, steps: Sequence[StepReading], off_after: StepReading,
              noise: float = 0.0) -> LampTable:
    """The lamp's table from its bracket (module rule). ValueError("bracket") unless `steps` hold
    each of ASK_LEVELS' non-zero levels once, ascending, between the two off readings in time."""
    if ([s.level for s in steps] != list(ASK_LEVELS[1:])
            or not off_before.at <= steps[0].at <= steps[-1].at <= off_after.at):
        raise ValueError("bracket")
    span = off_after.at - off_before.at
    cards: list[Xyz] = [(0.0, 0.0, 0.0)]
    glare_full = 0.0
    for step in steps:
        t = 0.0 if span <= 0 else (step.at - off_before.at) / span
        base = _between(off_before.card, off_after.card, t)
        own = tuple(max(0.0, v - b) for v, b in zip(step.card, base, strict=True))
        cards.append((max(own[0], cards[-1][0]), max(own[1], cards[-1][1]), max(own[2], cards[-1][2])))
        if step.level == ASK_LEVELS[-1]:
            glare_base = off_before.glare + (off_after.glare - off_before.glare) * t
            glare_full = max(0.0, step.glare - glare_base)
    full = cards[-1][1]
    drift = abs(off_after.card[1] - off_before.card[1]) + noise
    spread = float("inf") if full <= 0 else drift / full
    glare = 0.0 if full <= 0 else glare_full / full
    return LampTable(light_id, ASK_LEVELS, tuple(cards), glare, spread)


def needs_dark(table: LampTable) -> bool:
    return table.spread > AFTER_DARK_SPREAD


def _at(table: LampTable, percent: float) -> Xyz:
    share = table.share(percent)
    full = table.full
    if full[1] <= 0:
        return (0.0, 0.0, 0.0)
    # colour from the nearest measured level (a dimmed bulb warms), light from the table's Y
    nearest = min(range(len(table.levels)), key=lambda i: abs(table.levels[i] - percent))
    colour = table.card[nearest] if table.card[nearest][1] > 0 else full
    y = share * full[1]
    return (colour[0] / colour[1] * y, y, colour[2] / colour[1] * y)


def predicted(tables: Mapping[str, LampTable], levels: Mapping[str, float]) -> Xyz:
    """The lamps' light on the card at `levels` (percent per light id; a light not named is off): the
    sum of each table at its level."""
    total = [0.0, 0.0, 0.0]
    for light_id, percent in levels.items():
        table = tables.get(light_id)
        if table is None or percent <= 0:
            continue
        x, y, z = _at(table, percent)
        total[0] += x
        total[1] += y
        total[2] += z
    return (total[0], total[1], total[2])


def additivity_error(measured: Xyz, predicted_lamps: Xyz, daylight: Xyz) -> float:
    """|measured - (lamps + daylight)| in Y as a share of the prediction (inf for none)."""
    expected = predicted_lamps[1] + daylight[1]
    return float("inf") if expected <= 0 else abs(measured[1] - expected) / expected


def combinations(light_ids: Sequence[str], count: int, seed: int) -> list[dict[str, float]]:
    """`count` combinations of the lamps to check: each lamp on at a level from ASK_LEVELS[1:] or
    off, at least two lamps on, chosen by a small linear congruential generator from `seed` (so a
    run is repeatable from its id). Fewer than two lamps: none."""
    if len(light_ids) < 2:
        return []
    state = seed & 0x7FFFFFFF
    out: list[dict[str, float]] = []
    while len(out) < count:
        combo: dict[str, float] = {}
        for light_id in light_ids:
            state = (1103515245 * state + 12345) & 0x7FFFFFFF
            choice = state % (len(ASK_LEVELS))
            if choice:
                combo[light_id] = float(ASK_LEVELS[choice])
        if len(combo) >= 2:
            out.append(combo)
    return out
