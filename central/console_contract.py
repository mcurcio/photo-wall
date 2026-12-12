"""The console's contract with Central, exported for code generation: the one place the console's
types, limits, patterns and refusal codes come from (scripts/console_types.py turns it into
central/console/src/generated/ at build time; its --check test fails when they drift).

`console_contract()` answers one JSON object:

    {"schemas": {<name>: <JSON Schema>, ...},      # pydantic's, mode "validation" for a body the
                                                    # console sends, "serialization" for a view it reads
                                                    # and for a named alias (CONSOLE_ALIASES)
     "constants": {<NAME>: <number | string>, ...}, # values the console shows or steps by
     "refusals": {<Name>Refusal: [<code>, ...], ...}}  # each context's closed refusal vocabulary,
                                                     # under its Python enum's own name

Keys are sorted and every value is plain JSON, so the generated files are stable for an unchanged
contract. A model, constant or refusal vocabulary the console needs is added to the tables below,
never retyped in TypeScript.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, TypeAdapter

from central.central_errors.views import CentralErrorsView
from central.content_catalog.views import ReleasesView, VersionChoice
from central.displays.views import LightView, PictureHistoryView
from central.everyday.model import (
    ACK_LATE_SECONDS,
    END_LEAD,
    PAUSE_SECONDS,
    SKIP_LEAD,
    EverydayRefusal,
    PauseRefusal,
)
from central.everyday.views import (
    BackToNormalAnswer,
    BackToNormalRequest,
    CarryOnAnswer,
    NeverShowAnswer,
    NeverShowListView,
    NeverShowRequest,
    PauseAnswer,
    PauseRequest,
    SkipAnswer,
    SkipRequest,
)
from central.everyday_routes import (
    CARRY_ON,
    CARRY_ON_FRAME,
    FRAME_SKIPS,
    NEVER_SHOW,
    PAUSES,
    RUN_END,
    SHOW_AGAIN,
    WALL_SKIPS,
)
from central.fleet.central_layer import (
    CentralFaultView,
    CentralJobView,
    CentralLayerView,
    FrameNamed,
)
from central.fleet.models import TrialRefusal
from central.fleet.needs_you import (
    DisplayNeed,
    NeedsYou,
    NeedsYouCount,
    NodeNeed,
    PlayerNeed,
    PortNeed,
)
from central.fleet.node_calibration import TrialBegin, TrialEdit, TrialStep
from central.fleet.node_layers import NodeLayersView
from central.fleet.pi_reboot import (
    NODE_REBOOT_SECONDS,
    NODE_REBOOTS_PATH,
    NodeRebootRefusal,
    NodeRebootsView,
)
from central.fleet.player_restart import (
    PLAYER_RESTART_SECONDS,
    PLAYER_RESTARTS_PATH,
    PlayerRestartRefusal,
    PlayerRestartsView,
)
from central.fleet.position_history import PositionRestoreRefusal
from central.fleet.position_views import PositionHistoryView, PositionRestore
from central.frame_lighting.model import FrameLightingRefusal
from central.frame_lighting.paper_profiles import PaperProfileRefusal
from central.frame_lighting.views import PaperProfilesView, PaperProfileView
from central.frame_status.policy import CONTINUATION_LIMIT_SECONDS
from central.frame_status.views import HomeView
from central.home_routes import HOME
from central.infra.home_assistant import references
from central.infra.home_assistant.views import HomeAssistantStatesView
from central.infra.light_sensor_judge import PI_SOURCE
from central.infra.photo_library_store import THUMBNAIL_PATH
from central.operator_access.views import AccessView, LoggedOut, SessionView, SignInView
from central.registry import FrameTurnChange, FrameVideoChange
from central.room_light.model import (
    COLOUR_SENSORS_MAX,
    ROOM_LIGHT_NAME_MAX,
    SENSORS_MAX,
    ColourSensor,
    DrawnReportRefusal,
    ReportRefusal,
    RoomLight,
    RoomLightRefusal,
    Sensor,
)
from central.room_light.views import DrawnView, RefusedReportsView, RoomLightsView
from central.runtime import PAUSE_RANK, ShowNowRefusal
from contracts.central_api import InstallRefusal, InstallStarted
from contracts.frame_lighting import (
    BEAM_DEGREES_MAX,
    CLOSE_REACH_MM,
    FRAME_LIGHTS_MAX,
    GLOSS_INK,
    INK_DENSITY_MAX,
    INK_DENSITY_MIN,
    MAT_DEPTH_MM_MAX,
    MATTE_INK,
    SHEET_WHITENESS,
    WHITENESS_MIN,
    FrameLighting,
)
from contracts.kelvin import (
    KELVIN_STATED_MAX,
    KELVIN_STATED_MIN,
    KELVIN_TABLE_MAX,
    KELVIN_TABLE_MIN,
    KELVIN_TABLE_STEP,
)
from contracts.models import PREPARE_SECONDS
from contracts.node_picture import (
    MATCHED_LUX_MAX,
    MATCHED_LUX_MIN,
    PANEL_BLACK_MAX,
    PANEL_BLACK_MIN,
)
from contracts.room_light import (
    CENTRAL_LINE_MAX,
    LUX_MAX,
    ROOM_LIGHT_ID_PATTERN,
    ROOM_LIGHTS_MAX,
    LightColour,
    Lux,
    Reading,
)

CONSOLE_BODIES: Final[tuple[type[BaseModel], ...]] = (   # bodies the console sends (and RoomLight, a union)
    Sensor, ColourSensor, TrialBegin, TrialEdit, TrialStep, FrameLighting, PositionRestore, VersionChoice, FrameTurnChange,
    FrameVideoChange, SkipRequest, NeverShowRequest, PauseRequest, BackToNormalRequest)
CONSOLE_VIEWS: Final[tuple[type[BaseModel], ...]] = (    # answers the console reads
    RoomLightsView, DrawnView, RefusedReportsView, PaperProfileView, PaperProfilesView,
    PositionHistoryView, PictureHistoryView, LightView, HomeAssistantStatesView, ReleasesView, InstallStarted,
    CentralErrorsView, SignInView, SessionView, LoggedOut, AccessView, HomeView,
    PlayerRestartsView, NodeLayersView, NodeRebootsView,
    NodeNeed, PlayerNeed, PortNeed, DisplayNeed, NeedsYouCount, FrameNamed, CentralJobView, CentralFaultView, CentralLayerView,
    SkipAnswer, NeverShowAnswer, NeverShowListView, PauseAnswer, CarryOnAnswer, BackToNormalAnswer)
CONSOLE_ALIASES: Final[Mapping[str, object]] = {     # named types a view's fields take, by their name
    "Lux": Lux, "LightColour": LightColour, "Reading": Reading, "NeedsYou": NeedsYou}
# The seconds of each photo a Transition must leave free: the Player's preparation time
# (`Scene.check_transition` refuses a fade longer than each photo's seconds less this).
TRANSITION_FREE_SECONDS: Final = PREPARE_SECONDS
CONSOLE_CONSTANTS: Final[Mapping[str, float | int | str]] = {
    "FRAME_LIGHTS_MAX": FRAME_LIGHTS_MAX, "MAT_DEPTH_MM_MAX": MAT_DEPTH_MM_MAX, "CLOSE_REACH_MM": CLOSE_REACH_MM,
    "BEAM_DEGREES_MAX": BEAM_DEGREES_MAX, "WHITENESS_MIN": WHITENESS_MIN, "INK_DENSITY_MIN": INK_DENSITY_MIN,
    "INK_DENSITY_MAX": INK_DENSITY_MAX, "GLOSS_INK": GLOSS_INK, "MATTE_INK": MATTE_INK,
    "SHEET_WHITENESS": SHEET_WHITENESS, "LUX_MAX": LUX_MAX, "KELVIN_TABLE_MIN": KELVIN_TABLE_MIN,
    "KELVIN_TABLE_MAX": KELVIN_TABLE_MAX, "KELVIN_TABLE_STEP": KELVIN_TABLE_STEP, "ROOM_LIGHTS_MAX": ROOM_LIGHTS_MAX,
    "SENSORS_MAX": SENSORS_MAX, "COLOUR_SENSORS_MAX": COLOUR_SENSORS_MAX,
    "KELVIN_STATED_MIN": KELVIN_STATED_MIN, "KELVIN_STATED_MAX": KELVIN_STATED_MAX, "ROOM_LIGHT_NAME_MAX": ROOM_LIGHT_NAME_MAX,
    "ROOM_LIGHT_ID_PATTERN": ROOM_LIGHT_ID_PATTERN, "HOME_ASSISTANT_SOURCE": references.SOURCE, "PI_SOURCE": PI_SOURCE,
    "MATCHED_LUX_MIN": MATCHED_LUX_MIN, "MATCHED_LUX_MAX": MATCHED_LUX_MAX, "PANEL_BLACK_MIN": PANEL_BLACK_MIN,
    "PANEL_BLACK_MAX": PANEL_BLACK_MAX, "CENTRAL_LINE_MAX": CENTRAL_LINE_MAX,
    "TRANSITION_FREE_SECONDS": TRANSITION_FREE_SECONDS,
    # How long a Frame may carry on by itself before Central says it is behind, and where Home is read.
    "CONTINUATION_LIMIT_SECONDS": CONTINUATION_LIMIT_SECONDS, "HOME_PATH": HOME,
    # Where a Node's reboot and its Player's restart are asked (its page alone asks them), and after how long
    # one that has not ended reads late: Central judges both, the console only says how long.
    "NODE_REBOOT_SECONDS": NODE_REBOOT_SECONDS, "PLAYER_RESTART_SECONDS": PLAYER_RESTART_SECONDS,
    "REBOOTS_PATH": NODE_REBOOTS_PATH, "PLAYER_RESTARTS_PATH": PLAYER_RESTARTS_PATH,
    # Slice 3's everyday actions: where Skip, Previous and Never show are asked, how far ahead a
    # request's Frames move together, and when one not yet seen on its Frame is late.
    "WALL_SKIPS_PATH": WALL_SKIPS, "FRAME_SKIPS_PATH": FRAME_SKIPS, "NEVER_SHOW_PATH": NEVER_SHOW,
    "SHOW_AGAIN_PATH": SHOW_AGAIN, "SKIP_LEAD": SKIP_LEAD, "ACK_LATE_SECONDS": ACK_LATE_SECONDS,
    # Pause, Carry on and Back to normal: where each is asked, a pause's default length (setting
    # #86) and how far ahead a hand-made end is cut.
    "PAUSES_PATH": PAUSES, "CARRY_ON_PATH": CARRY_ON, "CARRY_ON_FRAME_PATH": CARRY_ON_FRAME,
    "PAUSE_SECONDS": PAUSE_SECONDS, "END_LEAD": END_LEAD, "RUN_END_PATH": RUN_END,
    # The rank of a pause's hold: a Show now's priority is below it (central/app.py
    # `ActivationRequest`), so Show now › Advanced checks it before it sends.
    "PAUSE_RANK": PAUSE_RANK,
    # Where a photo's thumbnail is read (the Never show list), its asset id appended.
    "THUMBNAIL_PATH": THUMBNAIL_PATH,
}
CONSOLE_REFUSALS: Final[tuple[type[StrEnum], ...]] = (   # each context's closed refusal enum
    RoomLightRefusal, FrameLightingRefusal, PaperProfileRefusal, ReportRefusal, DrawnReportRefusal, TrialRefusal,
    PositionRestoreRefusal, InstallRefusal, PlayerRestartRefusal,
    NodeRebootRefusal, EverydayRefusal, PauseRefusal, ShowNowRefusal,
)


def console_contract() -> dict[str, object]:
    """The contract above as one JSON-able object (deterministic for unchanged tables)."""
    schemas: dict[str, object] = {model.__name__: model.model_json_schema(mode="validation")
                                  for model in CONSOLE_BODIES}
    schemas["RoomLight"] = TypeAdapter(RoomLight).json_schema(mode="validation")
    schemas.update({name: TypeAdapter(alias).json_schema(mode="serialization")
                    for name, alias in CONSOLE_ALIASES.items()})
    schemas.update({model.__name__: model.model_json_schema(mode="serialization") for model in CONSOLE_VIEWS})
    contract = {"schemas": schemas, "constants": dict(CONSOLE_CONSTANTS),
                "refusals": {refusal.__name__: [code.value for code in refusal] for refusal in CONSOLE_REFUSALS}}
    return json.loads(json.dumps(contract, sort_keys=True))


__all__ = ["CONSOLE_ALIASES", "CONSOLE_BODIES", "CONSOLE_CONSTANTS", "CONSOLE_REFUSALS", "CONSOLE_VIEWS",
           "TRANSITION_FREE_SECONDS", "console_contract"]
