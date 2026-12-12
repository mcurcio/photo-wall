"""What a Frame's status is composed from (decision 0036, "The inputs"): one port per input, each
answering in its owner's own vocabulary or in plain facts, and `FrameStatusLog`. Pure.

None is new knowledge; the owner of each stays its judge. central/infra/frame_status_store.py
implements every port over PostgreSQL through that owner's own read, all in one transaction.
Every instant is on Central's clock, the one clock the policy compares with (the store places a
time its owner stamped by another clock there by its age), unless a field says otherwise.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from central.central_errors.views import FrameImpediment
from central.displays.model import Readiness
from central.everyday.ports import Showing
from central.frame_status.model import (
    Override,
    OverrideKind,
    ProblemCode,
    Row,
    SetupStep,
    StatusWord,
)
from central.kernel.transactions import Transaction
from central.power.model import PowerBecause
from contracts.fault_order import FaultLayer
from contracts.layers import PlayerWord, PortConnection
from contracts.node_output import Power, PowerResult
from contracts.node_state import OutputId

# The hub's state as its owner judges it (central/fleet/node_bus_presence.py `HubState`).
HubState = Literal["no_hub", "worker_stopped", "unreachable", "reachable"]
Reach = Literal["online", "offline", "cant_tell"]   # central/fleet/node_bus_presence.py `NodeReach`
InstallStep = Literal["downloading", "restarting"]   # contracts/central_api.py `InstallProgress`


@dataclass(frozen=True, slots=True)
class DisplayPower:
    """Should the display be on, why, and did the Pi carry it out (central/power/timetable.py,
    central/why/explain.py `power_why`). `resting` is the Resting rule's answer (`is_resting`);
    `result` the Pi's last attempt's (None: not heard for the latest change, or no attempt needed);
    `due_on_at` when the display is next due on (a live test's end, else the timetable's next
    change to on; None: none known, a hold until resumed)."""
    wanted: Power
    because: PowerBecause
    resting: bool
    result: PowerResult | None
    due_on_at: float | None


@dataclass(frozen=True, slots=True)
class Hub:
    """Central's hub: its state, and since when where its owner keeps a time (None: none kept)."""
    state: HubState
    since: float | None = None


@dataclass(frozen=True, slots=True)
class NodeHearing:
    """Does Central reach the Frame's Node (central/fleet/node_bus_presence.py `node_reach`).
    `enrolled_at`: when its Player last enrolled."""
    reach: Reach
    enrolled_at: float


@dataclass(frozen=True, slots=True)
class Picture:
    """What the Player last reported of its picture: the Player line's FrameReport for Central's
    generation of the Frame on its Output. Whether it counts is contracts/layers.py `frame_showing`'s.
    `continuing_since` is show time (decision 0032)."""
    showing: bool
    continuing_since: float | None


@dataclass(frozen=True, slots=True)
class OnTheWay:
    """Is something on the way for its Pi: an install's step (central/infra/player_versions.py) and
    when that step began (Central's clock; None: not known), how long its `restarting` step may
    count, and whether a reboot is in progress (both central/fleet/pi_reboot.py's: NODE_REBOOT_SECONDS,
    `reboots_under_way_in`)."""
    install: InstallStep | None = None
    install_since: float | None = None
    restart_allowed_seconds: float = 0.0
    rebooting: bool = False


@dataclass(frozen=True, slots=True)
class Preparation:
    """The Frame's photos in its Player's newest plan (central/coordination.py `frame_plans_in`):
    how many are planned, and how many the Player says it prepared or could not."""
    planned: int
    prepared: int
    failed: int


@dataclass(frozen=True, slots=True)
class PlanningTrouble:
    """One planning issue on the Frame (central/planning_outcome.py `PlanningIssue`), its code the
    Planner's own; `since` when the issue set it belongs to began."""
    code: str
    scene_id: str | None
    since: float | None


@dataclass(frozen=True, slots=True)
class SourceTrouble:
    """A library connection that needs a look (central/photo_library/model.py `NeedsALook`), and since when."""
    connection_ref: str
    since: float


@dataclass(frozen=True, slots=True)
class FrameFacts:
    """Everything one Frame's status is composed from, read in one transaction."""
    frame_id: str
    readiness: Readiness
    device_id: str | None = None                 # its Pi; None: unbound, or its Player has no device
    output_id: OutputId | None = None            # its HDMI port; None: unbound
    power: DisplayPower | None = None            # None: no Output
    hearing: NodeHearing | None = None           # None: no Player
    player: PlayerWord | None = None             # its Player's word, only while the Node is online; None: not stated
    player_unprepared: bool = False              # its Player is stopped because its software could not be prepared
    port: PortConnection | None = None           # its HDMI port after `cable_word`, only while the Node is online
    port_off: bool = False                       # its HDMI port states it is off on purpose, only while the Node is online
    dark: str | None = None                      # why its screen is dark, the code the wall shows (contracts/node_faults.py)
    at_fault: FaultLayer | None = None           # whose statement explains first that nothing is drawn there, also before it counts
    picture: Picture | None = None               # None: no report for Central's generation
    impediment: FrameImpediment | None = None    # None: not asked (no Output)
    on_the_way: OnTheWay = OnTheWay()
    preparation: Preparation | None = None
    planning: tuple[PlanningTrouble, ...] = ()
    unfilled: bool = False                       # its plan holds a span, not yet over, where a photo was wanted and none placed
    sources: tuple[SourceTrouble, ...] = ()
    override: Override | None = None
    paused: bool = False                         # a pause holds it (one of its overrides, decision 0036)
    scene_id: str | None = None                  # the Scene playing on it now (where its cause is stated)
    wanted: bool = False                         # a picture is to play on it now (the Runtime's Intent)
    # Slice 3 (decision 0036): what it shows and has shown, for the everyday actions; None where
    # the reading does not ask (the scheduler's status step), so nothing is offered then.
    showing: Showing | None = None


@dataclass(frozen=True, slots=True)
class HouseFacts:
    """What is true of the whole house: the hub, every library connection that needs a look and how
    many connections there are, since when each of the scheduler's failing steps fails (None: not known),
    the planning issues that name no Frame."""
    hub: Hub = Hub("no_hub")
    libraries: tuple[SourceTrouble, ...] = ()
    library_count: int = 0
    failing_steps: tuple[float | None, ...] = ()
    planning: tuple[PlanningTrouble, ...] = ()


# --- The ports: one per input ---------------------------------------------------------------------
#
# Each is asked of one reading: one transaction's view of the wall at one `now`
# (`StatusReading`), so every answer agrees with the others. A mapping is by Frame id unless its
# port says "by device id"; a Frame or Pi with nothing to say is absent.

class SetupFacts(Protocol):
    def readiness(self) -> Mapping[str, Readiness]:
        """Is each Frame set up (central/displays/model.py `readiness`): every Frame."""
        ...

    def pis(self) -> Mapping[str, str]:
        """Each bound Frame's Pi, its device id."""
        ...

    def outputs(self) -> Mapping[str, OutputId]:
        """Each bound Frame's HDMI port."""
        ...


class PowerFacts(Protocol):
    def power(self) -> Mapping[str, DisplayPower]:
        """Should each bound Frame's display be on, why, and did the Pi carry it out."""
        ...


class HearingFacts(Protocol):
    def hub(self) -> Hub:
        """Central's hub's state."""
        ...

    def hearing(self) -> Mapping[str, NodeHearing]:
        """Does Central reach each bound Frame's Node."""
        ...


class ScreenFacts(Protocol):
    """What each Frame's Node states now; a Frame whose Node is not online, or states nothing, is absent."""

    def players(self) -> Mapping[str, PlayerWord]:
        """Each Frame's Player's word."""
        ...

    def unprepared(self) -> frozenset[str]:
        """The Frames whose Player is stopped because its software could not be prepared (its Node's start)."""
        ...

    def cables(self) -> Mapping[str, PortConnection]:
        """Each Frame's HDMI port as a cable is judged by it (contracts/layers.py `cable_word`)."""
        ...

    def dark(self) -> Mapping[str, str]:
        """Each Frame whose screen its Node's statements say is dark (central/fleet/nothing_drawn.py), with
        the code the wall shows."""
        ...

    def off_on_purpose(self) -> frozenset[str]:
        """The Frames whose HDMI port states it is off on purpose."""
        ...

    def at_fault(self) -> Mapping[str, FaultLayer]:
        """For each Frame whose Node's statements explain why nothing is drawn on its port, whose comes
        first (contracts/fault_order.py `nothing_drawn`), also before the wall shows it."""
        ...


class PictureFacts(Protocol):
    def pictures(self) -> Mapping[str, Picture]:
        """Each Frame's report of its picture, for Central's generation of it on its Output."""
        ...


class ImpedimentFacts(Protocol):
    def impediments(self) -> Mapping[str, FrameImpediment]:
        """Does Central black each bound Frame (central/central_errors/compose.py `impediment`)."""
        ...


class OnTheWayFacts(Protocol):
    def on_the_way(self) -> Mapping[str, OnTheWay]:
        """Is something on the way for each Pi, by device id."""
        ...

    def preparation(self) -> Mapping[str, Preparation]:
        """Each Frame's photos in its Player's newest plan."""
        ...


class PlanningFacts(Protocol):
    def planning(self) -> Mapping[str | None, tuple[PlanningTrouble, ...]]:
        """The last planning pass's issues by the Frame each names; under None, those naming none."""
        ...

    def unfilled(self) -> frozenset[str]:
        """The Frames whose plan holds an unfilled span not yet over (contracts/models.py `UnfilledSpan`)."""
        ...


class SourceFacts(Protocol):
    def playing_scenes(self) -> Mapping[str, str]:
        """The Scene playing on each Frame now."""
        ...

    def wanted(self) -> frozenset[str]:
        """The Frames a picture is to play on now: each whose visible Intent is media (central/runtime.py
        `RuntimeView.for_target`). A Frame no Scene targets now, or one a Scene blacks, is absent:
        it is dark on purpose."""
        ...

    def sources(self) -> Mapping[str, tuple[SourceTrouble, ...]]:
        """For each Frame, the connections its playing Scene reads that need a look."""
        ...

    def libraries(self) -> tuple[tuple[SourceTrouble, ...], int]:
        """Every connection that needs a look, and how many connections there are."""
        ...


class OverrideFacts(Protocol):
    def overrides(self) -> tuple[Override, ...]:
        """Every hold, pause and takeover in force, each with its Frames; a Frame's own is the
        first here that names it."""
        ...


class ShowingFacts(Protocol):
    def showing(self) -> Mapping[str, Showing] | None:
        """What each bound Frame shows and has shown (central/everyday/ports.py `Showing`), for its
        everyday actions; None when this reading does not ask (nothing is then offered)."""
        ...


class SchedulerSteps(Protocol):
    def failing_steps(self) -> tuple[float | None, ...]:
        """Since when each of the scheduler's steps failing now fails (central/scheduler.py `StepHealth`)."""
        ...


class StatusReading(SetupFacts, PowerFacts, HearingFacts, ScreenFacts, PictureFacts, ImpedimentFacts, OnTheWayFacts,
                    PlanningFacts, SourceFacts, OverrideFacts, ShowingFacts, SchedulerSteps, Protocol):
    """Every input, read in one transaction at one instant."""

    @property
    def now(self) -> float:
        """Central's clock at this reading."""
        ...


def facts_of(reading: StatusReading) -> tuple[dict[str, FrameFacts], HouseFacts]:
    """Every Frame's facts and the house's, gathered from one reading. Pure: it only places each
    port's answer on its Frame (a Pi's answers on each Frame the Pi feeds)."""
    pis, power, hearing, dark = reading.pis(), reading.power(), reading.hearing(), reading.dark()
    players, unprepared, cables, outputs = reading.players(), reading.unprepared(), reading.cables(), reading.outputs()
    off, at_fault = reading.off_on_purpose(), reading.at_fault()
    pictures, impediments = reading.pictures(), reading.impediments()
    on_the_way, preparation, planning = reading.on_the_way(), reading.preparation(), reading.planning()
    unfilled, scenes, sources = reading.unfilled(), reading.playing_scenes(), reading.sources()
    overrides, wanted, showing = reading.overrides(), reading.wanted(), reading.showing()
    libraries, library_count = reading.libraries()
    frames = {}
    for frame_id, readiness in reading.readiness().items():
        device_id = pis.get(frame_id)
        frames[frame_id] = FrameFacts(
            frame_id=frame_id, readiness=readiness, device_id=device_id, output_id=outputs.get(frame_id),
            power=power.get(frame_id),
            hearing=hearing.get(frame_id), player=players.get(frame_id), player_unprepared=frame_id in unprepared,
            port=cables.get(frame_id),
            port_off=frame_id in off, dark=dark.get(frame_id), at_fault=at_fault.get(frame_id),
            picture=pictures.get(frame_id),
            impediment=impediments.get(frame_id),
            on_the_way=on_the_way.get(device_id, OnTheWay()) if device_id is not None else OnTheWay(),
            preparation=preparation.get(frame_id), planning=planning.get(frame_id, ()),
            unfilled=frame_id in unfilled, sources=sources.get(frame_id, ()),
            override=next((each for each in overrides if frame_id in each.frame_ids), None),
            paused=any(each.kind is OverrideKind.PAUSE and frame_id in each.frame_ids for each in overrides),
            scene_id=scenes.get(frame_id), wanted=frame_id in wanted,
            showing=None if showing is None else showing.get(frame_id, Showing()))
    house = HouseFacts(hub=reading.hub(), libraries=libraries, library_count=library_count,
                       failing_steps=reading.failing_steps(), planning=planning.get(None, ()))
    return frames, house


@dataclass(frozen=True, slots=True)
class StatusKey:
    """What of a Frame's status is kept: a change of any of these is a change of its status."""
    word: StatusWord | None
    setup: SetupStep | None
    row: Row
    problem: ProblemCode | None


@dataclass(frozen=True, slots=True)
class KeptStatus:
    """A Frame's kept row: its key, and since when its word (or setup step) has stood."""
    key: StatusKey
    since: float


class FrameStatusLog(Protocol):
    """The `frame_status` table and its records in Central's event log (for a person at the database: nothing
    reads them), in the caller's transaction."""

    def kept_in(self, tx: Transaction) -> Mapping[str, KeptStatus]:
        """Every Frame's kept row, by Frame id."""
        ...

    def record_in(self, tx: Transaction, frame_id: str, key: StatusKey, since: float) -> None:
        """Keep `frame_id`'s status as `key` since `since`, and append one record of the change to
        the event log. Called only for a Frame whose key differs from its kept row's."""
        ...


__all__ = ["DisplayPower", "FrameFacts", "FrameStatusLog", "HearingFacts", "HouseFacts", "Hub", "HubState",
           "ImpedimentFacts", "InstallStep", "KeptStatus", "NodeHearing", "OnTheWay", "OnTheWayFacts", "OverrideFacts",
           "Picture", "PictureFacts", "PlanningFacts", "PlanningTrouble", "PowerFacts", "Preparation", "Reach",
           "SchedulerSteps", "ScreenFacts", "SetupFacts", "ShowingFacts", "SourceFacts", "SourceTrouble", "StatusKey",
           "StatusReading",
           "facts_of"]
