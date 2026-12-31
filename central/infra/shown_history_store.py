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

    def wall_history_in(self, conn: Any, scene_ids: Iterable[str], *, now: float,
                        window_seconds: float, whole_seconds: float,
                        named: Iterable[str] = ()) -> WallHistory:
        # The per-second advance reads this, and a week of one-minute pictures is 10,000 rows, so
        # only the rows the Planner can tell apart leave the database: every reader of an older row
        # takes a latest one (central/wall_plan/order.py), and `latest` and `passes` find those.
        # Each half is index-backed (shown_photos_ends; shown_photos_pass, one max per named Scene).
        row = ", ".join("s." + column for column in _COLUMNS.split(", "))
        shown = conn.execute(
            "WITH latest AS ("
            "  SELECT asset_id, frame_id, scene_id, max(ends_at) AS ends_at FROM shown_photos "
            "  WHERE ends_at >= %(window)s "
            "  GROUP BY GROUPING SETS ((asset_id), (frame_id, scene_id))), "
            "passes AS ("
            "  SELECT s.scene_id, s.pass_number, s.asset_id, max(s.starts_at) AS starts_at "
            "  FROM unnest(%(scenes)s::text[]) AS named(scene_id) "
            "  CROSS JOIN LATERAL (SELECT max(pass_number) AS pass_number FROM shown_photos "
            "      WHERE scene_id = named.scene_id) AS current "
            "  JOIN shown_photos s ON s.scene_id = named.scene_id "
            "      AND s.pass_number = current.pass_number "
            "  GROUP BY s.scene_id, s.pass_number, s.asset_id) "
            f"SELECT {row} FROM shown_photos s WHERE s.ends_at >= %(whole)s "
            f"UNION SELECT {row} FROM shown_photos s "
            "    WHERE s.assignment_id = ANY(%(named)s) AND s.ends_at >= %(window)s "
            f"UNION SELECT {row} FROM latest l JOIN shown_photos s "
            "    ON s.ends_at = l.ends_at AND s.asset_id = l.asset_id "
            f"UNION SELECT {row} FROM latest l JOIN shown_photos s "
            "    ON s.ends_at = l.ends_at AND s.frame_id = l.frame_id AND s.scene_id = l.scene_id "
            f"UNION SELECT {row} FROM passes p JOIN shown_photos s "
            "    ON s.scene_id = p.scene_id AND s.pass_number = p.pass_number "
            "    AND s.asset_id = p.asset_id AND s.starts_at = p.starts_at "
            "ORDER BY starts_at, assignment_id",
            {"window": now - window_seconds, "whole": now - min(whole_seconds, window_seconds),
             "scenes": sorted(set(scene_ids)), "named": sorted(set(named))},
        ).fetchall()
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
