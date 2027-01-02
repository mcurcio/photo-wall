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
from central.display_setup.views import (
    DisplaySetupView,
    KeepRequest,
    RunRequest,
    RunStarted,
)
from central.displays.views import CorrectionEdit, LightView, PictureHistoryView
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
from central.fleet.node_log import NodeLogView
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
from central.frame_setup.views import (
    HoldChange,
    LightChangesChange,
    SettingSaid,
    SetupAnswer,
    SetupHere,
    SetupOpen,
    SetupRefusal,
    SetupStop,
    SetupView,
)
from central.frame_status.policy import CONTINUATION_LIMIT_SECONDS
from central.frame_status.views import HomeView
from central.home_routes import HOME, HOME_CHANGE_EVENT, HOME_CHANGES
from central.infra.daylight_model import DAYLIGHT_SOURCE
from central.infra.home_assistant import references
from central.infra.home_assistant.views import HomeAssistantStatesView
from central.infra.light_sensor_judge import PI_SOURCE
from central.installation_models import NAME_MAX
from central.library_routes import LIBRARY_THUMBNAIL
from central.node_queue_routes import FRAME_QUEUE_PATH
from central.node_queues.model import (
    SHOW_SECONDS_MAX,
    SHOW_SECONDS_MIN,
    FrameQueueRead,
    FrameQueues,
    QueueEdit,
    QueuePress,
    QueueRefusal,
    ShowSource,
)
from central.notification_routes import NOTIFICATIONS_PATH
from central.operator_access.views import AccessView, LoggedOut, SessionView, SignInView
from central.own_show_routes import OWN_SHOW_PATH
from central.own_shows.model import OWN_SECONDS_DEFAULT, OwnShowChoice, OwnShowView
from central.problems.model import (
    NOTIFICATION_NAME_MAX,
    TELL_AFTER_MINUTES_MAX,
    TELL_AFTER_MINUTES_MIN,
    ChannelRefusal,
    NotificationSettings,
)
from central.problems.views import ChannelAdd, ChannelChange, ChannelTested, NotificationsView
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
from central.runtime import DEFAULT_PREFIX
from central.show_now import (
    SHOW_NOW_SECONDS_MAX,
    SHOW_NOW_SECONDS_MIN,
    EverydayDefaults,
    ShowNowEnds,
    ShowNowRefusal,
    ShowNowRequest,
)
from central.show_now_routes import (
    ACTIVATIONS_PATH,
    EVERYDAY_DEFAULTS_PATH,
    RUN_CONTROL_PATH,
    SHOW_NOW_ENDS_PATH,
)
from central.wall_action_routes import (
    NEVER_SHOW_ENTRY_PATH,
    NEVER_SHOW_PATH,
    PAUSE_PATH,
    PAUSES_PATH,
    SKIPS_PATH,
)
from central.wall_actions.model import (
    NEVER_SHOW_UNDO_SECONDS,
    PAUSE_SECONDS_MAX,
    PAUSE_SECONDS_MIN,
    NeverShowAdded,
    NeverShowListView,
    NeverShowRequest,
    PauseRequest,
    PauseView,
    SkipAccepted,
    SkipRequest,
    WallActionRefusal,
)
from contracts.central_api import InstallRefusal, InstallStarted
from contracts.display_correction import TONE_KNOTS, TONE_MAX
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
from contracts.meter import METER_COLUMNS, METER_ROWS
from contracts.models import PREPARE_SECONDS
from contracts.node_picture import (
    MATCHED_LUX_MAX,
    MATCHED_LUX_MIN,
    PANEL_BLACK_MAX,
    PANEL_BLACK_MIN,
)
from contracts.node_queue import QUEUE_MAX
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
    FrameVideoChange, SkipRequest, PauseRequest, NeverShowRequest, ShowNowRequest, EverydayDefaults,
    RunRequest, KeepRequest, CorrectionEdit, SetupOpen, SetupAnswer, SetupHere, SetupStop, SettingSaid, HoldChange, LightChangesChange,
    NotificationSettings, ChannelAdd, ChannelChange, OwnShowChoice,
    QueueEdit, QueuePress, ShowSource)
CONSOLE_VIEWS: Final[tuple[type[BaseModel], ...]] = (    # answers the console reads
    RoomLightsView, DrawnView, RefusedReportsView, PaperProfileView, PaperProfilesView,
    PositionHistoryView, PictureHistoryView, LightView, HomeAssistantStatesView, ReleasesView, InstallStarted,
    CentralErrorsView, SignInView, SessionView, LoggedOut, AccessView, HomeView,
    PlayerRestartsView, NodeLayersView, NodeRebootsView,
    NodeNeed, PlayerNeed, PortNeed, DisplayNeed, NeedsYouCount, FrameNamed, CentralJobView, CentralFaultView, CentralLayerView,
    SkipAccepted, PauseView, NeverShowAdded, NeverShowListView, ShowNowEnds,
    DisplaySetupView, RunStarted, SetupView, NotificationsView, ChannelTested, NodeLogView, OwnShowView, FrameQueues, FrameQueueRead)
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
    "NOTIFICATIONS_PATH": NOTIFICATIONS_PATH, "NOTIFICATION_NAME_MAX": NOTIFICATION_NAME_MAX,
    "TELL_AFTER_MINUTES_MIN": TELL_AFTER_MINUTES_MIN, "TELL_AFTER_MINUTES_MAX": TELL_AFTER_MINUTES_MAX,
    "TRANSITION_FREE_SECONDS": TRANSITION_FREE_SECONDS,
    # How long a Frame may carry on by itself before Central says it is behind, and where Home is read.
    "CONTINUATION_LIMIT_SECONDS": CONTINUATION_LIMIT_SECONDS, "HOME_PATH": HOME,
    # A Frame's or a wall's name, and how the Default Scene's own activation is told from a person's.
    "NAME_MAX": NAME_MAX, "DEFAULT_SCENE_PREFIX": DEFAULT_PREFIX,
    # Decision 0039, the live map: Home's changes stream and its event, and a photo's picture at Central.
    "HOME_CHANGES_PATH": HOME_CHANGES, "HOME_CHANGE_EVENT": HOME_CHANGE_EVENT,
    "LIBRARY_THUMBNAIL_PATH": LIBRARY_THUMBNAIL,
    # Where a Node's reboot and its Player's restart are asked (its page alone asks them), and after how long
    # one that has not ended reads late: Central judges both, the console only says how long.
    "NODE_REBOOT_SECONDS": NODE_REBOOT_SECONDS, "PLAYER_RESTART_SECONDS": PLAYER_RESTART_SECONDS,
    "REBOOTS_PATH": NODE_REBOOTS_PATH, "PLAYER_RESTARTS_PATH": PLAYER_RESTARTS_PATH,
    # Decision 0036, slice 3: where the everyday actions are asked, their lengths' bounds, and how long
    # Never show offers Undo.
    "SKIPS_PATH": SKIPS_PATH, "PAUSES_PATH": PAUSES_PATH, "PAUSE_PATH": PAUSE_PATH,
    "NEVER_SHOW_PATH": NEVER_SHOW_PATH, "NEVER_SHOW_ENTRY_PATH": NEVER_SHOW_ENTRY_PATH,
    "ACTIVATIONS_PATH": ACTIVATIONS_PATH, "RUN_CONTROL_PATH": RUN_CONTROL_PATH,
    "EVERYDAY_DEFAULTS_PATH": EVERYDAY_DEFAULTS_PATH, "SHOW_NOW_ENDS_PATH": SHOW_NOW_ENDS_PATH,
    "PAUSE_SECONDS_MIN": PAUSE_SECONDS_MIN, "PAUSE_SECONDS_MAX": PAUSE_SECONDS_MAX,
    "SHOW_NOW_SECONDS_MIN": SHOW_NOW_SECONDS_MIN, "SHOW_NOW_SECONDS_MAX": SHOW_NOW_SECONDS_MAX,
    "NEVER_SHOW_UNDO_SECONDS": NEVER_SHOW_UNDO_SECONDS,
    # Decision 0041, display setup: the meter's grid (the card tap) and the correction's tone curves.
    "DAYLIGHT_SOURCE": DAYLIGHT_SOURCE, "METER_COLUMNS": METER_COLUMNS, "METER_ROWS": METER_ROWS, "TONE_KNOTS": TONE_KNOTS, "TONE_MAX": TONE_MAX,
    # Decision 0063: where a Node's own show is read, picked and stopped, and the length of each photo until
    # a person picks another.
    "OWN_SHOW_PATH": OWN_SHOW_PATH, "OWN_SECONDS_DEFAULT": OWN_SECONDS_DEFAULT,
    # Decision 0067: where a Frame's queue is read and asked for, how many photos it holds, and how long another source may be shown over it.
    "FRAME_QUEUE_PATH": FRAME_QUEUE_PATH, "QUEUE_MAX": QUEUE_MAX,
    "QUEUE_SHOW_SECONDS_MIN": SHOW_SECONDS_MIN, "QUEUE_SHOW_SECONDS_MAX": SHOW_SECONDS_MAX,
}
CONSOLE_REFUSALS: Final[tuple[type[StrEnum], ...]] = (   # each context's closed refusal enum
    RoomLightRefusal, FrameLightingRefusal, PaperProfileRefusal, ReportRefusal, DrawnReportRefusal, TrialRefusal,
    PositionRestoreRefusal, InstallRefusal, PlayerRestartRefusal,
    NodeRebootRefusal, WallActionRefusal, ShowNowRefusal, SetupRefusal, ChannelRefusal, QueueRefusal,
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
