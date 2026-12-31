"""Shown history over PostgreSQL (roadmap 5a; run ledger .claude/runs/photo-5a.md, slice O1).

`PgShownHistory` implements central.wall_plan.ports.ShownHistory and is the one home of migration
083's tables:
- `photo_selections`: what each offered layer shows (one row per assignment id, first write
  wins), written by coordination when it offers a plan;
- `shown_photos`: one row per layer its Player reported presented (owner, 2026-10-11: "“Shown”
  means it was displayed on a frame"), copied from its selection, written by coordination's
  `observe`.
Each row names its writer (`by`: "scheduler" for a selection, "node" for a shown row) and carries
its own time (decision 0034).
A layer planned wholly into wanted-off time (Night off, a hold: `power_store.wanted_off_in`) is
never recorded shown: planning carries on through Night off so the morning reveals current state,
but a photo shown to a dark room was not seen (Power and the week, F3).
Times are the layers' planned intervals on Central's clock (the coordinator's), as the Planner
compares them; `presented_at` is the observation's receipt time on that same clock.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Final

from central.actor import Actor
from central.infra.power_store import wanted_off_in
from central.wall_plan.order import KeptStill, PhotoShowing, WallHistory

# How long a shown row is kept. Longer than the longest no-repeat window (365 days), so a pass
# older than this restarts from what remains (design parked note "Shown-history retention").
SHOWN_KEEP_SECONDS: Final = 400 * 86400
# How long a selection is kept after its layer ends (its presented report may arrive late).
SELECTION_KEEP_SECONDS: Final = 86400

_COLUMNS: Final = ("assignment_id, asset_id, frame_id, scene_id, pass_number, starts_at, ends_at, "
                   "fade_in, after_end")


def _showing(row: dict) -> PhotoShowing:
    return PhotoShowing(
        assignment_id=row["assignment_id"], asset_id=row["asset_id"], frame_id=row["frame_id"],
        scene_id=row["scene_id"], pass_number=row["pass_number"], start=row["starts_at"],
        end=row["ends_at"], fade_in=row["fade_in"], after_end=row["after_end"],
    )


class PgShownHistory:
    """Stateless; every method runs in the caller's transaction (coordination's)."""

    def record_selected_in(self, conn: Any, showings: Iterable[PhotoShowing], *, by: Actor) -> None:
        rows = [(s.assignment_id, s.asset_id, s.frame_id, s.scene_id, s.pass_number, s.start,
                 s.end, s.fade_in, s.after_end, by) for s in showings]
        if not rows:
            return
        with conn.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO photo_selections ({_COLUMNS}, by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                rows,
            )

    def record_presented_in(self, conn: Any, assignment_id: str, presented_at: float, *,
                            by: Actor) -> bool:
        selected = conn.execute(
            "SELECT frame_id, starts_at, ends_at FROM photo_selections WHERE assignment_id=%s",
            (assignment_id,),
        ).fetchone()
        if selected is None or wanted_off_in(conn, selected["frame_id"], selected["starts_at"],
                                             selected["ends_at"]):
            return False
        conn.execute(
            f"INSERT INTO shown_photos ({_COLUMNS}, presented_at, by) "
            f"SELECT {_COLUMNS}, %s, %s FROM photo_selections WHERE assignment_id=%s "
            "ON CONFLICT DO NOTHING",
            (presented_at, by, assignment_id),
        )
        return True

    def record_uncovered_in(self, conn: Any, showing: PhotoShowing, presented_at: float, *,
                            by: Actor) -> None:
        if wanted_off_in(conn, showing.frame_id, showing.start, showing.end):
            return
        conn.execute(
            f"INSERT INTO shown_photos ({_COLUMNS}, presented_at, by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (showing.assignment_id, showing.asset_id, showing.frame_id, showing.scene_id,
             showing.pass_number, showing.start, showing.end, showing.fade_in, showing.after_end,
             presented_at, by))

    def current_pass_in(self, conn: Any, scene_id: str) -> int:
        row = conn.execute("SELECT max(pass_number) AS pass_number FROM shown_photos WHERE scene_id=%s",
                           (scene_id,)).fetchone()
        return row["pass_number"] or 1

    def wall_history_in(self, conn: Any, scene_ids: Iterable[str], *, now: float,
                        window_seconds: float, whole_seconds: float,
                        named: Iterable[str] = ()) -> WallHistory:
        # The per-second advance reads this, and a week of one-minute pictures is 10,000 rows, so
        # only the rows the Planner can tell apart leave the database: every reader of an older row
        # takes a latest one (central/wall_plan/order.py). `history` is every row a reader may
        # know, index-backed (shown_photos_ends; shown_photos_pass, one max per named Scene); the
        # joins mark the latest ones. No group's row repeats, so nothing is sorted or made unique.
        # A layer's kind is its id's first word: a paced picture (`paced-`) and another of the same
        # Frame and Scene have different readers.
        columns = ", ".join("s." + column for column in _COLUMNS.split(", "))
        read = conn.execute(
            "WITH current AS ("
            "  SELECT named.scene_id, (SELECT max(pass_number) FROM shown_photos "
            "      WHERE scene_id = named.scene_id) AS pass_number "
            "  FROM unnest(%(scenes)s::text[]) AS named(scene_id)), "
            "history AS MATERIALIZED ("
            f"  SELECT {columns}, split_part(s.assignment_id, '-', 1) AS kind, "
            "      c.scene_id IS NOT NULL AS in_pass "
            "  FROM shown_photos s LEFT JOIN current c "
            "      ON c.scene_id = s.scene_id AND c.pass_number = s.pass_number "
            "  WHERE s.ends_at >= %(since)s "
            f"  UNION ALL SELECT {columns}, split_part(s.assignment_id, '-', 1), true "
            "  FROM current c JOIN shown_photos s "
            "      ON s.scene_id = c.scene_id AND s.pass_number = c.pass_number "
            "  WHERE s.ends_at < %(since)s), "
            "photos AS (SELECT asset_id, max(ends_at) AS ends_at FROM history GROUP BY asset_id), "
            "passes AS (SELECT scene_id, asset_id, max(starts_at) AS starts_at FROM history "
            "    WHERE in_pass GROUP BY scene_id, asset_id), "
            "frames AS (SELECT frame_id, scene_id, kind, max(starts_at) AS starts_at, "
            "    max(ends_at) AS ends_at FROM history GROUP BY frame_id, scene_id, kind) "
            f"SELECT {columns} FROM history s "
            "LEFT JOIN photos ON photos.asset_id = s.asset_id AND photos.ends_at = s.ends_at "
            "LEFT JOIN passes ON s.in_pass AND passes.scene_id = s.scene_id "
            "    AND passes.asset_id = s.asset_id AND passes.starts_at = s.starts_at "
            "LEFT JOIN frames ON frames.frame_id = s.frame_id AND frames.scene_id = s.scene_id "
            "    AND frames.kind = s.kind "
            "WHERE s.ends_at >= %(whole)s OR photos.asset_id IS NOT NULL "
            "    OR passes.asset_id IS NOT NULL "
            "    OR s.starts_at = frames.starts_at OR s.ends_at = frames.ends_at "
            f"UNION ALL SELECT {columns} FROM shown_photos s WHERE s.assignment_id = ANY(%(named)s) "
            "ORDER BY starts_at, assignment_id",
            {"since": now - max(window_seconds, whole_seconds), "whole": now - whole_seconds,
             "scenes": sorted(set(scene_ids)), "named": sorted(set(named))},
        ).fetchall()
        shown = {row["assignment_id"]: row for row in read}.values()     # a named one may be there twice
        selected = conn.execute(
            f"SELECT {_COLUMNS} FROM photo_selections WHERE ends_at > %s "
            "ORDER BY starts_at, assignment_id",
            (now,),
        ).fetchall()
        # Each Frame's latest started layer that set what it keeps, offered or presented: a
        # covered layer is drawn, so its after-state applies, but its Player never reports it
        # presented (and a report can be lost); the offered selection names it either way, and
        # shown_photos holds the older history once selections are pruned. The Frame keeps a
        # photo only when that layer said "keep_this_photo" (a later "keep_nothing" clears it).
        # One index-backed row per Frame and table (photo_selections_kept, shown_photos_kept).
        kept = conn.execute(
            "SELECT f.id AS frame_id, k.asset_id, k.starts_at + k.fade_in AS since, k.after_end "
            "FROM frames f CROSS JOIN LATERAL ("
            "  SELECT * FROM ("
            "    (SELECT asset_id, starts_at, fade_in, after_end, assignment_id "
            "     FROM photo_selections WHERE frame_id = f.id AND after_end <> 'leave_as_is' "
            "       AND starts_at <= %s ORDER BY starts_at DESC, assignment_id DESC LIMIT 1) "
            "    UNION ALL "
            "    (SELECT asset_id, starts_at, fade_in, after_end, assignment_id "
            "     FROM shown_photos WHERE frame_id = f.id AND after_end <> 'leave_as_is' "
            "     ORDER BY starts_at DESC, assignment_id DESC LIMIT 1)) AS latest "
            "  ORDER BY starts_at DESC, assignment_id DESC LIMIT 1) AS k",
            (now,),
        ).fetchall()
        return WallHistory(
            shown=tuple(_showing(row) for row in shown),
            selected=tuple(_showing(row) for row in selected),
            kept=tuple(
                KeptStill(frame_id=row["frame_id"], asset_id=row["asset_id"], since=row["since"])
                for row in kept if row["after_end"] == "keep_this_photo"
            ),
        )

    def last_shown_in(self, conn: Any, frame_ids: Iterable[str], scene_ids: Iterable[str], *,
                      limit: int) -> dict[tuple[str, str], tuple[str, ...]]:
        rows = conn.execute(
            "SELECT f.id AS frame_id, s.id AS scene_id, l.asset_id "
            "FROM unnest(%s::text[]) AS f(id) CROSS JOIN unnest(%s::text[]) AS s(id) "
            "CROSS JOIN LATERAL (SELECT asset_id, starts_at FROM shown_photos "
            "    WHERE frame_id = f.id AND scene_id = s.id ORDER BY starts_at DESC LIMIT %s) AS l "
            "ORDER BY f.id, s.id, l.starts_at DESC",
            (sorted(set(frame_ids)), sorted(set(scene_ids)), limit)).fetchall()
        found: dict[tuple[str, str], dict[str, None]] = {}
        for row in rows:
            found.setdefault((row["frame_id"], row["scene_id"]), {})[row["asset_id"]] = None
        return {key: tuple(assets) for key, assets in found.items()}

    def prune_in(self, conn: Any, *, now: float) -> None:
        conn.execute("DELETE FROM photo_selections WHERE ends_at < %s",
                     (now - SELECTION_KEEP_SECONDS,))
        conn.execute("DELETE FROM shown_photos WHERE ends_at < %s", (now - SHOWN_KEEP_SECONDS,))
