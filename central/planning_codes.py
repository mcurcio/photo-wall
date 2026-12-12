"""Who states each of the Planner's issue codes (pure, stdlib only): the one home both Home
(central/frame_status/policy.py) and Central's own state on Hardware (central/fleet/central_layer.py)
read, so they cannot sort one trouble differently.

A Scene's Photo source that could not be read, and a Frame no photo could be placed on, are the
Scene's to state (its Photos step, the Source's card): Central works, and nothing changes until a
person changes the Scene or its Source. Every other code, one this Central does not know among
them, is Central's own: what it could not work out of the coming hour."""
from __future__ import annotations

from typing import Final

# A Scene's Photo source could not be read.
SOURCE_PLANNING_CODES: Final[frozenset[str]] = frozenset({
    "source_missing", "source_empty", "source_not_ready", "asset_preparation_failed"})
# No photo could be placed (central/planner.py `_UNFILLED_CODES`' values, held equal by a test).
PHOTO_PLANNING_CODES: Final[frozenset[str]] = frozenset({
    "no_eligible_candidates", "no_photo_free", "authored_no_eligible_alternative"})
SCENE_PLANNING_CODES: Final[frozenset[str]] = SOURCE_PLANNING_CODES | PHOTO_PLANNING_CODES


def centrals_own(code: str) -> bool:
    """Whether Central states the issue `code` of itself (not the Scene, through its Photos step)."""
    return code not in SCENE_PLANNING_CODES


__all__ = ["PHOTO_PLANNING_CODES", "SCENE_PLANNING_CODES", "SOURCE_PLANNING_CODES", "centrals_own"]
