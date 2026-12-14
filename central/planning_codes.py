"""The Planner's issue codes, closed, and who states each (pure, stdlib only): the one home the Planner
(central/planner.py `Diagnostic`), the planning outcome (central/planning_outcome.py), Home
(central/frame_status/policy.py) and Central's own state on Hardware (central/fleet/central_layer.py)
read, so none of them can sort one trouble differently, and a code nobody placed cannot exist.

Who states a code is which vocabulary holds it. A Scene's Photo source that could not be read, and a
Frame no photo could be placed on, are the Scene's (`ScenePlanningCode`: its Photos step, the Source's
card): Central works, and nothing changes until a person changes the Scene or its Source. What Central
could not work out of the coming hour is Central's own (`CentralPlanningCode`). Every code is real
trouble a person can see: what the Planner does by design (a showing a Runtime command or a wall action
ended, withdrawn by the next offer; a photo on its way, central/wall_plan/assignment.py
`photo_on_its_way`) is no code at all."""
from __future__ import annotations

from enum import StrEnum
from typing import Final


class ScenePlanningCode(StrEnum):
    """What a Scene states, through its Photos step and its Sources' cards."""
    SOURCE_MISSING = "source_missing"
    SOURCE_EMPTY = "source_empty"
    SOURCE_NOT_READY = "source_not_ready"
    ASSET_PREPARATION_FAILED = "asset_preparation_failed"
    NO_ELIGIBLE_CANDIDATES = "no_eligible_candidates"
    NO_PHOTO_FREE = "no_photo_free"
    AUTHORED_NO_ELIGIBLE_ALTERNATIVE = "authored_no_eligible_alternative"


class CentralPlanningCode(StrEnum):
    """What Central states of itself: part of the coming hour it could not work out."""
    INTENT_REFUSED = "intent_refused"
    PLAN_SHORTENED = "plan_shortened"
    FRAME_UNBOUND = "frame_unbound"
    LOCK_STALE_AUTHORITY = "lock_stale_authority"


PlanningCode = ScenePlanningCode | CentralPlanningCode

# A Scene's Photo source could not be read.
SOURCE_PLANNING_CODES: Final[frozenset[ScenePlanningCode]] = frozenset({
    ScenePlanningCode.SOURCE_MISSING, ScenePlanningCode.SOURCE_EMPTY, ScenePlanningCode.SOURCE_NOT_READY,
    ScenePlanningCode.ASSET_PREPARATION_FAILED})
# No photo could be placed (central/planner.py `_UNFILLED_CODES`' values, held equal by a test).
PHOTO_PLANNING_CODES: Final[frozenset[ScenePlanningCode]] = frozenset(ScenePlanningCode) - SOURCE_PLANNING_CODES
SCENE_PLANNING_CODES: Final[frozenset[ScenePlanningCode]] = frozenset(ScenePlanningCode)
_CENTRALS: Final[frozenset[CentralPlanningCode]] = frozenset(CentralPlanningCode)


def centrals_own(code: PlanningCode) -> bool:
    """Whether Central states the issue `code` of itself (not the Scene, through its Photos step)."""
    return code in _CENTRALS


__all__ = ["PHOTO_PLANNING_CODES", "SCENE_PLANNING_CODES", "SOURCE_PLANNING_CODES", "CentralPlanningCode",
           "PlanningCode", "ScenePlanningCode", "centrals_own"]
