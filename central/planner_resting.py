"""Which shows nobody sees, and what the Runtime's timeline says of them then (decision 0058). Pure.

A Run beneath another that shows something opaque on a Frame **rests** there once its Player holds
the picture it goes on with: its turns leave the timeline before anything plans them. This module
alone decides that, before the wall actions, the videos and the paced Runs are read; what it answers
is an ordinary timeline without the turns nobody sees, so nothing after it knows of resting but
through `Rested`.

Rules this module owns, for one Run on one Frame:
- **Covered** (`_covered`). It becomes covered when the Player reports a picture of a Run above it
  seen, the one due now or the one before it (a report comes a moment after a picture does), or black
  above it has faded in. It stays covered until the last show above it ends, or its
  Player reports its resting picture seen: the Player alone knows that nothing above can play.
- **Until when** (`_reach`): the end of everything above it, the timeline's turns and the offered
  layers alike (a video may run past its Run), less the last fade-out. Not known: past the timeline.
- **What comes back** (`uncovered_turn`): one picture from that instant to where its turns are
  rejoined, by the rule after a video (central/wall_plan/video_turns.py `turn_after`), laid only in
  the last minute (`LAID_BEFORE`), when what is above is settled. Like every offered layer it is the
  fact afterwards: found again by its id, whatever is above it by then.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from central.planner_paced import LineKey, Rest, is_paced
from central.runtime import Intent
from central.wall_actions.model import WallActions
from central.wall_actions.policy import successor_id
from central.wall_plan.order import PhotoShowing, WallHistory
from central.wall_plan.video_turns import JOIN, Turn, turn_after
from contracts.continuation import REST_PREFIX, cover_reach
from contracts.models import DarkSpan, Layer, stack_order

LAID_BEFORE: Final = 60.0
"""Seconds before a rest ends that its picture is laid: two of coordination's renewals."""


@dataclass(frozen=True, slots=True)
class RestFacts:
    """What the Players say, by Run and Frame. `frames`: those whose Player reads resting shows.
    `offered`: the resting picture in each Player's latest offer. `held`: those whose file it holds."""

    frames: frozenset[str] = frozenset()
    offered: Mapping[LineKey, Layer] = field(default_factory=dict)
    held: frozenset[LineKey] = frozenset()


@dataclass(frozen=True, slots=True)
class Covered:
    """A Run nobody sees on a Frame. `turn`: one of its turns there, for its Scene's facts."""

    key: LineKey
    turn: Intent
    asset_refs: tuple[str, ...]      # its hand-placed photos there, the one it rests on first
    prefer: str | None               # the photo it rests on
    until: float | None              # when its Run ends here
    dark: DarkSpan | None
    held: bool = False               # its turns left the timeline: its Player holds its picture


@dataclass(slots=True)
class Rested:
    """The timeline without what nobody sees."""

    intents: list[Intent] = field(default_factory=list)
    covered: list[Covered] = field(default_factory=list)
    paced: dict[LineKey, Rest] = field(default_factory=dict)
    prefer: dict[str, str] = field(default_factory=dict)     # by the id of the turn it comes back in
    gone: set[str] = field(default_factory=set)              # offered layers of a resting Run
    # When a Run with a covered one beneath it on the Frame ends, also past the timeline: a Player on its
    # own shows it no longer than that.
    ends: dict[LineKey, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Piece:
    start: float
    end: float
    fade_in: float
    fade_out: float
    black: bool = False


@dataclass(slots=True)
class _Show:
    """One Run on one Frame."""

    key: LineKey
    intents: list[Intent]
    offered: list[Layer]             # its layers in its Player's latest offer, not over
    pieces: list[_Piece] = field(default_factory=list)       # when it is opaque
    seen_from: float = -math.inf     # the start of its latest picture seen
    seen_to: float = -math.inf       # and the end
    over: list[PhotoShowing] = field(default_factory=list)     # its pictures seen that are over
    repeated: PhotoShowing | None = None    # the latest its Player showed by itself, uncovered
    paused: Layer | None = None      # what a pause holds of it, which outlasts its Run

    @property
    def precedence(self) -> tuple[int, int, int]:
        return max((intent.precedence for intent in self.intents),
                   default=stack_order(self.paused)[:3] if self.paused is not None else (0, 0, 0))

    def due_from(self, now: float) -> float:
        """The start of its picture due at `now`; `now` when it has none."""
        return max((piece.start for piece in self.pieces if piece.start <= now < piece.end), default=now)

    @property
    def body(self) -> list[Intent]:
        return [each for each in self.intents if each.phase == "body"]

    @property
    def turns(self) -> list[Intent]:
        return [each for each in self.body if each.kind == "media"]


def rest(intents: Iterable[Intent], *, facts: RestFacts, locks: Mapping[str, Layer],
         offered: Collection[str], history: WallHistory, actions: WallActions,
         identify: Callable[[Intent], str], ends: Mapping[str, float], now: float,
         prepared_until: float, known_until: float, paused: Collection[Layer] = ()) -> Rested:
    """The timeline `intents` (which reaches `known_until`) with every resting Run's turns left out
    and each uncovered one's next turn begun where it comes back. `identify`: an Intent's assignment
    id. `ends`: when each Run ends by the stops it has now, for those that have one. A dark span is
    stated only where it reaches past `prepared_until`: before that it is layers. `paused`: what each
    pause in force holds, to when it ends; it hides what is beneath it past its Run's end too."""
    result = Rested(intents=list(intents))
    dropped: dict[LineKey, Callable[[Intent], bool]] = {}
    added: list[Intent] = []
    held = {successor_id(each.layer.assignment_id, str(pause.pause_id))
            for pause in actions.pauses for each in pause.held}
    causes = [*(str(skip.skip_id) for skip in actions.skips),
              *(str(entry.entry_id) for entry in actions.never.values())]
    for shows in _shows(result.intents, facts.frames, locks, offered, history, held, paused, now).values():
        for show in shows:
            if not show.turns:
                continue
            above = [other for other in shows if other.precedence > show.precedence]
            key, picture = show.key, facts.offered.get(show.key)
            rested = picture is not None and not any(
                layer.start <= now < layer.end for layer in show.offered)
            pieces = [piece for other in above for piece in other.pieces]
            reach, fade_out = _reach(pieces, now)
            comes_back = max(now, reach - fade_out)
            covered = comes_back > now + JOIN and _covered(show, above, rested, now)
            if not covered:
                if rested:
                    repeated = show.repeated
                    playing = repeated is not None and repeated.end > now
                    _come_back(result, show, repeated.start if playing else now,
                               repeated.asset_id if playing else _asset(picture), identify, dropped, added)
                else:
                    _as_offered(show, identify, causes, dropped, added, now)
                continue
            result.ends.update({other.key: ends[other.key[0]] for other in above if other.key[0] in ends})
            result.covered.append(_describe(show, above, picture, ends, now, prepared_until, known_until,
                                            held=key in facts.held))
            if key not in facts.held:
                _as_offered(show, identify, causes, dropped, added, now)
                continue
            near = reach < known_until - JOIN and comes_back <= now + LAID_BEFORE
            if near:
                _come_back(result, show, comes_back, _asset(picture), identify, dropped, added)
            else:
                dropped[key] = lambda _intent: True
                if is_paced(show.turns[0]):
                    result.paced[key] = Rest(show.turns[0].logical_origin, math.inf)
            result.gone.update(layer.assignment_id for layer in show.offered
                               if not near or layer.start < comes_back - show.turns[0].lead_seconds - JOIN)
    result.covered = [replace(each, until=result.ends.get(each.key)) if each.until is None else each
                      for each in result.covered]
    result.intents = [intent for intent in result.intents
                      if (gone := dropped.get((intent.run_id, intent.target.removeprefix("frame:"))))
                      is None or not gone(intent)] + added
    return result


# --- What is on each Frame --------------------------------------------------------------------------

def _shows(intents: Sequence[Intent], frames: frozenset[str], locks: Mapping[str, Layer],
           offered: Collection[str], history: WallHistory, held: Collection[str],
           paused: Collection[Layer], now: float) -> dict[str, list[_Show]]:
    turns: dict[LineKey, dict[tuple, Intent]] = {}
    for intent in intents:
        frame_id = intent.target.removeprefix("frame:")
        if intent.kind != "actuator" and frame_id in frames:
            turns.setdefault((intent.run_id, frame_id), {})[
                (intent.interval_start, intent.interval_end, intent.phase, intent.kind)] = intent
    layers: dict[LineKey, list[Layer]] = {}
    for identity, layer in locks.items():
        # A pause's held picture is not its Run's: what follows a pause is the wall actions'.
        if identity in offered and identity not in held:
            layers.setdefault((layer.run_id, layer.frame_id), []).append(layer)
    pauses = {(layer.run_id, layer.frame_id): layer for layer in paused if layer.frame_id in frames}
    rows: dict[str, list[PhotoShowing]] = {}
    for row in history.shown:
        rows.setdefault(row.frame_id, []).append(row)
    found: dict[str, list[_Show]] = {}
    for key in sorted(turns.keys() | pauses.keys()):
        show = _Show(key=key, intents=sorted(turns.get(key, {}).values(), key=lambda i: i.interval_start),
                     offered=layers.get(key, []), paused=pauses.get(key))
        show.pieces = _opaque(show)
        found.setdefault(key[1], []).append(show)
        if not show.intents:
            continue
        first = show.intents[0]
        for row in rows.get(key[1], ()):
            if row.scene_id != first.scene_id or row.start < first.logical_origin - JOIN:
                continue
            if row.assignment_id.startswith(REST_PREFIX):
                if show.repeated is None or row.start > show.repeated.start:
                    show.repeated = row
                continue
            if row.end <= now:
                show.over.append(row)
            if row.start > show.seen_from:
                show.seen_from, show.seen_to = row.start, row.end
    return found


def _opaque(show: _Show) -> list[_Piece]:
    """When the show hides what is beneath it, by its turns and by what was offered; never where a
    picture that may be seen through (a PNG) was."""
    pieces = [_Piece(each.shows_from, each.interval_end, each.fade_in_seconds, each.fade_out_seconds,
                     each.kind == "black") for each in show.intents if each.base_opacity == 1]
    pieces += [_Piece(layer.start, layer.end, layer.fade_in, layer.fade_out)
               for layer in show.offered if layer.presentation == "media" and layer.opacity == 1]
    for layer in show.offered:
        if layer.variant is not None and layer.variant.see_through:
            pieces = [part for piece in pieces for part in _without(piece, layer.start, layer.end)]
    held = show.paused
    if held is not None:
        pieces = [part for piece in pieces for part in _without(piece, held.start, held.end)]
        if held.opacity == 1 and held.variant is not None and not held.variant.see_through:
            pieces.append(_Piece(held.start, held.end, 0, held.fade_out))
    return pieces


def _without(piece: _Piece, start: float, end: float) -> list[_Piece]:
    if piece.end <= start or piece.start >= end:
        return [piece]
    return [_Piece(low, high, fade_in, fade_out, piece.black) for low, high, fade_in, fade_out in (
        (piece.start, start, piece.fade_in, 0), (end, piece.end, 0, piece.fade_out)) if high - low > JOIN]


def _reach(pieces: Sequence[_Piece], at: float) -> tuple[float, float]:
    """How far `pieces` cover from `at` without a gap, and the last one's fade-out."""
    return cover_reach(((piece.start, piece.end, piece.fade_out) for piece in pieces), at)


def _covered(show: _Show, above: Sequence[_Show], rested: bool, now: float) -> bool:
    """Whether what stands above `show` is seen (the module docstring), given that it stands there."""
    if any(piece.black and piece.start + piece.fade_in <= now < piece.end
           for other in above for piece in other.pieces):
        return True
    seen = max((other.seen_from for other in above), default=-math.inf)
    if show.repeated is not None and show.repeated.start > seen:
        return False            # its Player uncovered it, and has seen nothing above it since
    return rested or any(other.seen_to >= other.due_from(now) - JOIN for other in above)


def _describe(show: _Show, above: Sequence[_Show], picture: Layer | None, ends: Mapping[str, float],
              now: float, prepared_until: float, known_until: float, *, held: bool) -> Covered:
    # One turn's facts whatever the time is, so that the picture stays the same one.
    turn = min(show.turns, key=lambda each: (each.source_refs, each.asset_refs))
    last = max(each.interval_end for each in show.intents)
    refs = dict.fromkeys(ref for each in sorted(
        show.turns, key=lambda each: (each is not turn, each.interval_start)) for ref in each.asset_refs)
    prefer = _asset(picture)
    if prefer in refs:
        refs = dict.fromkeys((prefer, *refs))
    dark = None
    black = sorted((piece for other in above for piece in other.pieces if piece.black),
                   key=lambda piece: piece.start)
    for piece in black:
        end, _ = _reach(black, piece.start)
        if end > max(prepared_until, now):
            of_run = next(other for other in above if any(each is piece for each in other.pieces))
            dark = DarkSpan(start=of_run.intents[0].logical_origin if piece.start <= now else piece.start,
                            until=end if end < known_until - JOIN else ends.get(of_run.key[0]))
            break
    return Covered(key=show.key, turn=turn, asset_refs=tuple(refs), prefer=prefer,
                   until=last if last < known_until - JOIN else None, dark=dark, held=held)


def _asset(picture: Layer | None) -> str | None:
    return picture.variant.asset_id if picture is not None and picture.variant is not None else None


# --- What comes back --------------------------------------------------------------------------------

def rejoining(rejoined: Intent, turn: float, end: float, lead: float) -> Intent:
    """The turn a Run takes from `turn`, after a video or a rest, to where it rejoins its turns: the
    one it rejoins, to `end`, shown from `lead` before it. Never its Run's first, so it waits for no
    grant."""
    half = (end - turn + lead) / 2
    return rejoined.model_copy(update={
        "interval_start": turn, "shows_from": turn - lead, "interval_end": end,
        "cycle_index": max(1, rejoined.cycle_index),
        "fade_in_seconds": min(rejoined.fade_in_seconds, half),
        "fade_out_seconds": min(rejoined.fade_out_seconds, half)})


def uncovered_turn(turns: Sequence[Intent], at: float) -> Intent | None:
    """The turn a Run of these `turns` comes back in at `at`, at full strength at once. None: it comes
    back as one of them starts, or none is left."""
    if not turns:
        return None
    first = turns[0]
    seconds = first.turn_seconds or first.interval_end - first.interval_start
    spans = [Turn(str(index), each.interval_start, each.interval_end) for index, each in enumerate(turns)]
    if at < first.interval_start - JOIN:       # it came back in a turn that is over by now
        spans.insert(0, Turn("0", min(at, first.interval_start - seconds), first.interval_start))
    after = turn_after(at, spans, seconds)
    if after is None:
        return None
    return rejoining(turns[int(after.rejoins.turn_id)], at, after.end, 0).model_copy(
        update={"fade_in_seconds": 0.0})


def _come_back(result: Rested, show: _Show, at: float, prefer: str | None,
               identify: Callable[[Intent], str], dropped: dict, added: list[Intent]) -> None:
    """`show` from `at` on, its first picture `prefer`."""
    if is_paced(show.turns[0]):
        result.paced[show.key] = Rest(show.turns[0].logical_origin, at, prefer)
        return
    turn = uncovered_turn(show.turns, at)
    dropped[show.key] = _before(at, at if turn is None else turn.interval_end)
    first = turn or next((each for each in show.turns if each.interval_start >= at - JOIN), None)
    if turn is not None:
        added.append(turn)
    if first is not None and prefer is not None:
        result.prefer[identify(first)] = prefer


def _as_offered(show: _Show, identify: Callable[[Intent], str], causes: Sequence[str], dropped: dict,
                added: list[Intent], now: float) -> None:
    """`show` with the turn it came back in at an earlier pass, found by its offered layer, or by what was
    seen once a video in it is over: a picture no turn of the timeline names, whose id is that of the turn
    a rest ending as it starts would leave. What follows it is read from it, not from the turn it cut."""
    if is_paced(show.turns[0]):
        return
    known = {identify(each) for each in show.intents}
    # None that began before the turns there are now can end in one of them.
    earliest = show.turns[0].interval_start - 2 * (show.turns[0].turn_seconds or 0)
    for layer in sorted((*(layer for layer in show.offered if layer.presentation == "media"),
                         *(row for row in show.over if row.start >= earliest)), key=lambda each: -each.start):
        if layer.assignment_id in known:
            continue
        turn = uncovered_turn(show.turns, layer.start)
        if turn is None or turn.interval_end <= now:    # over: a video in it plays on (`_apply_videos`)
            continue
        own = identify(turn)
        if layer.assignment_id == own or any(
                layer.assignment_id == successor_id(own, cause) for cause in causes):
            dropped[show.key] = _before(layer.start, turn.interval_end)
            added.append(turn)
            return


def _before(at: float, end: float) -> Callable[[Intent], bool]:
    """What of a Run that comes back at `at`, its first picture to `end`, is no longer in the
    timeline: its body's turns that start before then, and whatever else is over at `at`."""
    return lambda intent: (intent.interval_start < end - JOIN if intent.phase == "body"
                           else intent.interval_end <= at + JOIN)


__all__ = ["LAID_BEFORE", "Covered", "RestFacts", "Rested", "rejoining", "rest", "uncovered_turn"]
