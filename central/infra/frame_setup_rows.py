"""The setup by eye's rows as other stores need them (decision 0048; migration 144), in the caller's
transaction: the live sitting's test picture and lease and the hold (the picture document), whether a
sitting is open (the picture session and Position's trial refuse beside one), and the `typed` match a
hand edit leaves. The repository that writes the rest is central/infra/frame_setup_store.py; both sit
under central/infra/display_store.py, which this module never imports.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from psycopg.types.json import Jsonb

from central.actor import Actor
from central.frame_setup.model import SEEN, Dimming, Match, Seen, StateSeen, TypedSeen
from central.frame_setup.tools import ToolId
from central.frame_setup.work_out import dimming_found
from contracts.display_correction import IDENTITY_CORRECTION
from contracts.frame_lighting import FrameLighting
from contracts.node_kept_pictures import DisplayPicture, Hold
from contracts.node_picture import SignalRange, TestPatternAsk
from contracts.tuning import TestPattern

# A frames row `f` and this join give SETUP_COLUMNS (null with no sitting or an ended one, no hold, or a sitting made
# for another Display than `d`, the one seen).
SETUP_JOIN: Final = ("LEFT JOIN frame_setup_sittings st ON st.frame_id=f.id AND st.display_id=d.id AND st.ended IS NULL "
                     "LEFT JOIN frame_holds fh ON fh.frame_id=f.id")
SETUP_COLUMNS: Final = ("st.lease_until AS setup_lease_until, st.drawing AS setup_drawing, st.ask AS setup_ask, "
                        "(st.sitting->>'plain_lux')::float8 AS setup_plain_lux, "
                        "st.sitting->>'signal_range' AS setup_signal_range, "
                        "fh.brighter AS hold_brighter, fh.warmer AS hold_warmer, fh.until AS hold_until")

# A sitting that sets the house's lamps, or matches a card by them as they are.
NEEDS_LAMPS: Final = "(lamp_asks IS NOT NULL OR sitting->>'kind' IS NOT NULL)"


# A sitting under way at the time given: not ended, and its lease not over.
SITTING_LIVE: Final = "(ended IS NULL AND lease_until > %s)"


def setup_test_pattern(row: Mapping[str, Any], now: float) -> TestPatternAsk | None:
    """The live sitting's drawing as the test picture asked for; None with none, or once it lapsed."""
    if row["setup_lease_until"] is None or row["setup_lease_until"] <= now or row["setup_drawing"] is None:
        return None
    return TestPatternAsk(TestPattern.DRAWING, int(row["setup_ask"]), None,
                          tuple(tuple(box) for box in row["setup_drawing"]))  # type: ignore[misc]


def setup_plain_lux(row: Mapping[str, Any], now: float) -> float | None:
    """The live sitting shows the photo as it was before anything was set up (flow.py `Sitting.plain_lux`)."""
    return None if row["setup_lease_until"] is None or row["setup_lease_until"] <= now else row["setup_plain_lux"]


def setup_signal_range(row: Mapping[str, Any], now: float) -> SignalRange | None:
    """The signal range the live sitting tries: the Display's own stands until the sitting keeps it."""
    live = row["setup_lease_until"] is not None and row["setup_lease_until"] > now
    return SignalRange(row["setup_signal_range"]) if live and row["setup_signal_range"] else None


def setup_hold(row: Mapping[str, Any]) -> Hold | None:
    return None if row["hold_until"] is None else Hold(row["hold_brighter"], row["hold_warmer"], row["hold_until"])


def next_setup_deadline_in(conn: Any, device_id: str, now: float) -> float | None:
    """When the next sitting or hold on the Node's Frames ends; None with none."""
    row = conn.execute(
        "SELECT least((SELECT min(st.lease_until) FROM frames f JOIN frame_setup_sittings st ON st.frame_id=f.id "
        "WHERE f.device_id=%(device)s AND st.ended IS NULL AND st.lease_until > %(now)s), "
        "(SELECT min(fh.until) FROM frames f JOIN frame_holds fh ON fh.frame_id=f.id "
        "WHERE f.device_id=%(device)s AND fh.until > %(now)s)) AS deadline",
        {"device": device_id, "now": now}).fetchone()
    return None if row["deadline"] is None else float(row["deadline"])


def sitting_open_in(conn: Any, *, now: float, frame_id: str | None = None, display_id: UUID | None = None) -> bool:
    """Whether a part of the setup is under way at the Frame, or on the Display."""
    return conn.execute(f"SELECT 1 FROM frame_setup_sittings WHERE {SITTING_LIVE} AND (frame_id=%s OR display_id=%s)",  # noqa: S608
                        (now, frame_id, display_id)).fetchone() is not None


# ---- Matches ----

@dataclass(frozen=True)
class MadeWith:
    """What a match was made with: the tool, Central's version and the setup file's number."""
    sitting_id: UUID
    tool: ToolId
    central_version: str
    file_number: int


def matches_in(conn: Any, frame_id: str, display_id: UUID) -> tuple[Match, ...]:
    """The standing matches at the Frame on the Display, oldest first."""
    return tuple(Match(row["match_id"], float(row["at"]), int(row["display_state"]), SEEN.validate_json(row["seen"]))
                 for row in conn.execute(
        "SELECT match_id, at, display_state, seen::text AS seen FROM setup_matches WHERE frame_id=%s AND display_id=%s "
        "AND withdrawn_at IS NULL ORDER BY at, match_id", (frame_id, display_id)).fetchall())


def begun_frames_in(conn: Any, *, but: str) -> list[str]:
    """Every other Frame with a setup by eye."""
    return [row["frame_id"] for row in conn.execute(
        "SELECT DISTINCT frame_id FROM setup_matches WHERE frame_id<>%s AND kind='state' AND withdrawn_at IS NULL "
        "ORDER BY frame_id", (but,)).fetchall()]


def dimming_elsewhere_in(conn: Any, responses: Mapping[str, Callable[[float], float]], *, but: str) -> dict[str, Dimming]:
    """How each kind of bulb dims as the other Frames' matches found it (whatever display they were made
    on), the newest finding."""
    newest: dict[str, Dimming] = {}
    for row in conn.execute(
            "SELECT DISTINCT frame_id, display_id FROM setup_matches WHERE frame_id<>%s AND kind='light' "
            "AND seen->'low'='true' AND withdrawn_at IS NULL", (but,)).fetchall():
        for bulb, found in dimming_found(matches_in(conn, row["frame_id"], row["display_id"]), responses).items():
            if bulb not in newest or found.at > newest[bulb].at:
                newest[bulb] = found
    return newest


def append_matches_in(conn: Any, frame_id: str, display_id: UUID, seen: tuple[Seen, ...], *, now: float,
                      made_with: MadeWith | None, by: Actor) -> None:
    """Append what was seen, in order, each a moment after the last row; a row that opens a display
    state counts the states up. `made_with`: None for values typed by hand."""
    newest = conn.execute(
        "SELECT max(at) AS at, count(*) FILTER (WHERE kind='state') AS states FROM setup_matches WHERE frame_id=%s "
        "AND display_id=%s AND withdrawn_at IS NULL", (frame_id, display_id)).fetchone()
    at, states = max(now, (newest["at"] or 0.0) + 1e-3), int(newest["states"])
    for one in seen:
        states += isinstance(one, StateSeen)
        conn.execute(
            "INSERT INTO setup_matches (match_id, frame_id, display_id, sitting_id, kind, display_state, seen, at, "
            "created_by, tool, central_version, file_number) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (uuid.uuid4(), frame_id, display_id, None if made_with is None else made_with.sitting_id, one.kind,
             max(0, states - 1), Jsonb(one.model_dump(mode="json")), at, by,
             *((None, None, None) if made_with is None else (made_with.tool, made_with.central_version, made_with.file_number))))
        at += 1e-3


def _begun_in(conn: Any, column: str, value: object) -> list[tuple[str, UUID]]:
    """The (Frame, Display) pairs whose setup began, by one of the two."""
    return [(row["frame_id"], row["display_id"]) for row in conn.execute(
        f"SELECT DISTINCT frame_id, display_id FROM setup_matches WHERE {column}=%s AND kind='state' "  # noqa: S608
        "AND withdrawn_at IS NULL", (value,)).fetchall()]


def typed_picture_in(conn: Any, display_id: UUID, before: DisplayPicture, after: DisplayPicture, *, now: float,
                     by: Actor) -> None:
    """A Display's light, correction or Hearth's settings changed by hand (Done, Copy, a Restore, a measured
    setup): it wins until a newer match about the same thing. Nothing where no setup by eye began."""
    light, was = after.light, before.light
    corrected = after.correction != before.correction
    kelvin = after.software.colour_temperature_kelvin != before.software.colour_temperature_kelvin
    gamma = after.software.gamma_tenths != before.software.gamma_tenths
    if light == was and not (corrected or kelvin or gamma):
        return
    plain = after.correction == IDENTITY_CORRECTION
    seen = TypedSeen(matched_lux=light.matched_lux if light.matched_lux != was.matched_lux else None,
                     black=light.black if light.black != was.black else None,
                     glass=light.glass if light.glass != was.glass else None, corrected=corrected, kelvin=kelvin, gamma=gamma,
                     tone=after.correction.tone if corrected and not plain else None,
                     matrix=after.correction.matrix if corrected and not plain else None)
    for frame_id, display in _begun_in(conn, "display_id", display_id):
        append_matches_in(conn, frame_id, display, (seen,), now=now, made_with=None, by=by)


def typed_lights_in(conn: Any, frame_id: str, before: FrameLighting, after: FrameLighting, *, now: float,
                    by: Actor) -> None:
    """The Frame's lights changed by hand (Position's Save, a Restore): each changed light wins until it
    is matched again."""
    def views(lighting: FrameLighting) -> dict[str, tuple[Any, ...]]:
        by_light: dict[str, tuple[Any, ...]] = {}
        for view in lighting.lights:
            by_light[view.light] = (*by_light.get(view.light, ()), view)
        return by_light
    was, now_are = views(before), views(after)
    changed = tuple(light for light in dict.fromkeys((*was, *now_are)) if was.get(light) != now_are.get(light))
    if not changed:
        return
    seen = TypedSeen(changed_lights=changed, lights=tuple(view for light in changed for view in now_are.get(light, ())))
    for frame, display_id in _begun_in(conn, "frame_id", frame_id):
        append_matches_in(conn, frame, display_id, (seen,), now=now, made_with=None, by=by)


__all__ = ["NEEDS_LAMPS", "MadeWith", "SETUP_COLUMNS", "SETUP_JOIN", "SITTING_LIVE", "append_matches_in", "begun_frames_in", "dimming_elsewhere_in", "matches_in", "next_setup_deadline_in", "setup_hold",
           "setup_plain_lux", "setup_signal_range", "setup_test_pattern", "sitting_open_in", "typed_lights_in", "typed_picture_in"]
