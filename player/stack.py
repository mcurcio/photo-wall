"""A Frame's stack of shows (decision 0058): when a show held beneath the others plays. Pure: no
renderer, clock or file.

The Player alone knows what can play. A resting show is **uncovered** from the instant nothing opaque
above it can: the end of what stands there now, or at once when that fails. It is asked anew at every
pass, so a picture above that arrives in time takes the uncovering back; once uncovered it plays on,
its picture never swapped, until something above it is drawn opaque and more follows (`uncovered_at`).
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable

from contracts.continuation import Cover, cover_reach
from contracts.models import DarkSpan, Layer, RestingShow, stack_order


def stands_over(layer: Layer, show: RestingShow, *, own_slots: Collection[str]) -> bool:
    """Whether `layer` of the show's Output counts as above `show`: one of a Run above it, or of its own
    Run laid by Central, which takes over; never a slot of the resting show itself (`own_slots`)."""
    if layer.run_id == show.run_id:
        return layer.assignment_id not in own_slots
    return stack_order(layer)[:3] > stack_order(show.picture)[:3]


def cover(layer: Layer, start: float, end: float) -> Cover | None:
    """What `layer`, drawn over [start, end), hides beneath it, its fades included: its picture is on its
    way in or out. None: it may be seen through."""
    if layer.opacity < 1 or (layer.variant is not None and layer.variant.media_type == "image/png"):
        return None
    return (start, end, layer.fade_out)


def dark_cover(dark: DarkSpan) -> Cover:
    return (dark.start, math.inf if dark.until is None else dark.until, 0.0)


def uncovered_at(covers: Iterable[Cover], *, now: float, lead: float, since: float | None,
                 hidden: bool) -> float | None:
    """The instant a resting show plays from, as far as `lead` seconds ahead; None while it is
    covered past that. `since`: the last answer. `hidden`: something above it is drawn opaque now."""
    end, fade_out = cover_reach(covers, now)
    if since is not None and since <= now:
        return None if hidden and end > now + lead else since
    return None if end > now + lead else max(now, end - fade_out)


__all__ = ["cover", "dark_cover", "stands_over", "uncovered_at"]
