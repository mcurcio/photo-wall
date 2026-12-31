"""A Scene's pace: when its Frames move on (decision 0054). Pure.

The setting is one tagged value (`Pace`), so a choice that means nothing cannot be stored. In step is
decision 0043's behaviour and none of the rules below touch it; a Run at another pace is `paced`: its
pictures follow each other by their own lengths, not by the Runtime's equal turns.

Rules this module owns (one home each):
- **How long a photo shows** (`photo_end`): its Scene's seconds; the Run's last one takes what is left
  when that is under half of them.
- **How long a step lasts** (`step_end`): One video leads.
- **What a paced picture is called** (`paced_id`): worked out from the picture before it and when its
  turn starts, and never an id already used, because a Player refuses other content under an id it
  holds.
- **What a paced Run is on one Frame** (`PacedLine`): the facts every picture of it is laid by.

What a Run's Frames do next, given what Central offered, is central/planner_paced.py; choosing the
photos is the walk (central/wall_plan/assignment.py).
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Annotated, Final, Literal

from pydantic import Field

from central.wall_plan.video_turns import SHORTEST
from contracts.models import AfterEnd, EndsEarly, Model

PACED: Final = "paced-"
"""Every paced picture's assignment id starts with it, so what a paced Run offered is known by its id
alone (a layer names no Scene)."""


class InStep(Model):
    """Photos change together; a video plays to its end, then its Frame rejoins (decision 0043)."""

    kind: Literal["in_step"] = "in_step"


class EachOnItsOwn(Model):
    """Each Frame moves on when its own picture ends."""

    kind: Literal["each_on_its_own"] = "each_on_its_own"


class LongestLeads(Model):
    """Every Frame moves on when the longest picture ends; `ends_early` is what a shorter video's
    Frame shows until then."""

    kind: Literal["one_video_leads"] = "one_video_leads"
    leader: Literal["longest"] = "longest"
    ends_early: EndsEarly = "hold_last"


class ShortestLeads(Model):
    """Every Frame moves on when the shortest video ends."""

    kind: Literal["one_video_leads"] = "one_video_leads"
    leader: Literal["shortest"] = "shortest"


OneVideoLeads = Annotated[LongestLeads | ShortestLeads, Field(discriminator="leader")]
Pace = Annotated[InStep | EachOnItsOwn | OneVideoLeads, Field(discriminator="kind")]


@dataclass(frozen=True, slots=True)
class PacedLine:
    """One paced Run's body on one Frame: what each of its pictures there is laid by."""

    pace: EachOnItsOwn | LongestLeads | ShortestLeads
    seconds: float                       # the Scene's per photo
    lead: float                          # how long before its turn a following picture starts to show
    fade_in: float
    fade_out: float                      # of a picture another follows
    last_fade_out: float                 # of the Run's last picture
    after_end: AfterEnd
    last_after_end: AfterEnd
    body_ends_at: float | None           # None: not known yet
    covered: tuple[tuple[float, float], ...] = ()    # when a higher show has the Frame
    heard: bool = True                   # Central hears from the Frame's Pi

    @property
    def in_steps(self) -> bool:
        return self.pace.kind == "one_video_leads"

    def seen_at(self, at: float) -> bool:
        """Whether a picture on this Frame can be seen at `at`: only then may it set a step's length."""
        return self.heard and not any(start <= at < end for start, end in self.covered)

    def is_last(self, end: float) -> bool:
        """Whether a picture ending at `end` is the Run's last here."""
        return self.body_ends_at is not None and end >= self.body_ends_at - SHORTEST

    def keeps(self, end: float) -> AfterEnd:
        """What the Scene keeps after a picture ending at `end` (a video keeps less:
        central/wall_plan/assignment.py `layer_after_end`)."""
        return self.last_after_end if self.is_last(end) else self.after_end

    def leads_into(self, start: float, end: float) -> float:
        """How long before `end` the picture after one on screen [start, end) starts to show."""
        return min(self.lead, (end - start) / 2)

    def fades(self, start: float, end: float, *, last: bool) -> tuple[float, float]:
        """A picture's (fade in, fade out), cut to fit a short one."""
        length = end - start
        if self.lead == 0:                       # through black: each at most half of it
            return (min(self.fade_in, length / 2),
                    min(self.last_fade_out if last else self.fade_out, length / 2))
        fade_in = min(self.fade_in, length)
        return fade_in, min(self.last_fade_out if last else 0.0, length - fade_in)


def photo_end(start: float, seconds: float, limit: float | None) -> float:
    """When a photo whose turn starts at `start` ends. `limit`: nothing of the line goes past it (its
    Run's end, or the next picture already offered); None: no such instant."""
    end = start + seconds
    if limit is None:
        return end
    # What is left after `end`, under half a photo's seconds, is this one's too.
    return limit if limit - end < seconds / 2 else end


def step_end(pace: LongestLeads | ShortestLeads, photos_end: float, *, videos: Sequence[float],
             photos: bool) -> float:
    """When a step ends: `videos` are when each of its videos would, `photos` whether it holds a photo,
    `photos_end` when a photo in it would (`photo_end`)."""
    if not videos:
        return photos_end
    if pace.leader == "shortest":
        return min(videos)
    return max((*videos, photos_end) if photos else videos)


def paced_id(previous: str, turn: float, taken: Collection[str]) -> str:
    """The assignment id of the picture after `previous` whose turn starts at `turn`: the first not
    `taken` (one Central offered and withdrew keeps its id)."""
    again = 0
    while True:
        canonical = json.dumps([previous, float(turn), again], separators=(",", ":"), allow_nan=False)
        identity = PACED + hashlib.sha256(canonical.encode()).hexdigest()[:32]
        if identity not in taken:
            return identity
        again += 1


__all__ = ["PACED", "EachOnItsOwn", "InStep", "LongestLeads", "OneVideoLeads", "Pace", "PacedLine",
           "ShortestLeads", "paced_id", "photo_end", "step_end"]
