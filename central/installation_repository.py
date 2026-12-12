"""PostgreSQL adapter for Installation session queries."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from central.displays.model import Readiness
from central.infra.display_store import (
    DISPLAY_SIZE_COLUMNS,
    DISPLAY_SIZE_JOIN,
    POSITION_COLUMNS,
    SEEN_DISPLAY_JOIN,
    frame_display_mm,
    frame_readiness,
)
from central.infra.node_players import ENROLLED_PLAYERS, node_of_player_in
from contracts.frame_lighting import FrameLighting
from contracts.models import Calibration, OutputBinding
from contracts.time import Clock


def output_binding(row: Mapping[str, Any]) -> OutputBinding:
    """The one mapping of a frames row joined with its binding (`output_id`) and its seen Display's
    size (DISPLAY_SIZE_COLUMNS) to an OutputBinding (frame box run fb-9): the Frame's generation,
    configuration revision, Position and lighting, and the Display's picture area as built
    (`frame_display_mm`; None when none is seen or it states none)."""
    return OutputBinding(
        output_id=row["output_id"],
        frame_id=row["id"],
        generation=row["generation"],
        configuration_revision=row["configuration_revision"],
        calibration=Calibration.model_validate(row["calibration"]),
        lighting=FrameLighting.model_validate(row["lighting"]),
        display_mm=frame_display_mm(row),
    )


class PostgresInstallationRepository:
    def __init__(self, clock: Clock):
        self.clock = clock

    @staticmethod
    def authenticate_in(conn, token: str) -> dict | None:
        if not isinstance(token, str) or not 32 <= len(token) <= 256:
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        return conn.execute(
            f"SELECT p.id,p.authority_epoch FROM {ENROLLED_PLAYERS} WHERE p.token_hash=%s",  # noqa: S608
            (digest,),
        ).fetchone()

    @staticmethod
    def bound_player_count_in(conn) -> int:
        """Number of players adopted into a frame: the Nodes a Frame's binding names (`frames.device_id`),
        each with the one Player bound through it.

        A Frame's binding is the sole "bound" signal: a player that netboots or
        enrolls but is never adopted into a frame is named by none and is excluded, and
        `Registry.retire` refuses a bound player, so retired players
        are excluded too. These are the same columns `configuration_in`/`inventory`
        derive `is_bound` from -- the count is not re-deriving that logic, it
        aggregates the same rows.
        """
        return conn.execute(
            "SELECT count(DISTINCT device_id) AS n FROM frames"
        ).fetchone()["n"]

    def active_sessions_in(self, conn) -> tuple[dict, ...]:
        """Every unretired Player's id and authority_epoch, ordered by id, read without a row lock
        (it guards no write: each Player's configuration takes its own locks only when it writes,
        `Coordinator._configuration`)."""
        return tuple(
            conn.execute(
                f"SELECT p.id,p.authority_epoch FROM {ENROLLED_PLAYERS} ORDER BY p.id"  # noqa: S608
            ).fetchall()
        )

    @staticmethod
    def session_is_current_in(
        conn, player_id: str, authority_epoch: int, *, lock: bool = False
    ) -> bool:
        suffix = " FOR SHARE OF p" if lock else ""
        return (
            conn.execute(
                f"SELECT 1 FROM {ENROLLED_PLAYERS} WHERE p.id=%s AND p.authority_epoch=%s" + suffix,  # noqa: S608
                (player_id, authority_epoch),
            ).fetchone()
            is not None
        )

    def configuration_in(
        self, conn, player_id: str, authority_epoch: int, *, lock: bool = True
    ) -> dict[str, list[OutputBinding]] | None:
        """The bindings of the Player's Node (`output_binding` of each), and those whose Frame is ready, under
        a share lock on its session and Frames; None when the session is not current.
        The one query of a Player's configuration (Registry.configuration_in delegates here).
        `lock=False` reads the same without the share locks, for a caller that writes nothing
        from it (a row lock takes a transaction id: a WAL flush at commit)."""
        if not self.session_is_current_in(conn, player_id, authority_epoch, lock=lock):
            return None
        rows = conn.execute(
            f"SELECT f.*,{POSITION_COLUMNS},{DISPLAY_SIZE_COLUMNS} FROM frames f "  # noqa: S608
            f"{SEEN_DISPLAY_JOIN} {DISPLAY_SIZE_JOIN} "
            "WHERE f.device_id=%s ORDER BY f.output_id" + (" FOR SHARE OF f" if lock else ""),
            (node_of_player_in(conn, player_id),),
        ).fetchall()
        bindings = [output_binding(row) for row in rows]
        return {
            "bindings": bindings,
            "execution_bindings": [
                binding
                for binding, row in zip(bindings, rows, strict=True)
                if frame_readiness(row) is Readiness.READY
            ],
        }
