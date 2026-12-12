"""A Frame's status: the vocabulary (decision 0036, "The shapes"). Pure.

Central sends codes; every string a person reads is the console's, worded from the generated
contract (central/console_contract.py). Each vocabulary here is closed, so a code the console does
not word fails its typecheck. Instants are Central's clock (seconds since the epoch).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Final, Literal

from pydantic import Field

from central.everyday.model import Asked
from central.power.model import PowerBecause
from contracts.identifiers import Identifier
from contracts.models import Instant, Model
from contracts.node_output import Power
from contracts.node_state import OutputId


class StatusWord(StrEnum):
    """The six status words (design language §6), their one home in Central."""
    NOT_SHOWING = "not-showing"
    CANT_TELL = "cant-tell"
    NEEDS_A_LOOK = "needs-a-look"
    GETTING_READY = "getting-ready"
    SHOWING = "showing"
    RESTING = "resting"


# The design language's order, worst first; Showing and Resting are equally good.
WORST_FIRST: Final[tuple[StatusWord, ...]] = (
    StatusWord.NOT_SHOWING, StatusWord.CANT_TELL, StatusWord.NEEDS_A_LOOK, StatusWord.GETTING_READY,
    StatusWord.SHOWING, StatusWord.RESTING)
GOOD: Final[frozenset[StatusWord]] = frozenset({StatusWord.SHOWING, StatusWord.RESTING})
ALL_GOOD: Final = "all-good"
HouseWord = StatusWord | Literal["all-good"]


class SetupStep(StrEnum):
    """Setup is not status: the step a Frame's setup waits on."""
    NEEDS_A_PI = "needs-a-pi"
    DISPLAY_CHANGED = "display-changed"
    CHECK_POSITION = "check-position"


class Row(StrEnum):
    """The decision table's rows (policy.py `ROWS`), in its order."""
    SETUP = "setup"                              # 1
    CENTRAL_CANT_HEAR = "central-cant-hear"      # 2
    ON_THE_WAY = "on-the-way"                    # 3
    PI_NOT_HEARD = "pi-not-heard"                # 4
    RESTING = "resting"                          # 5
    WONT_SHOW = "wont-show"                      # 6
    DISPLAY_STAYED_ON = "display-stayed-on"      # 7
    DARK = "dark"                                # 8
    CENTRAL_BLACKS = "central-blacks"            # 9
    NOTHING_WANTED = "nothing-wanted"            # 10 as built: black, and nothing is to play
    NOT_ON_SCREEN = "not-on-screen"              # 10
    SHOWING_WITH_TROUBLE = "showing-with-trouble"  # 11
    SHOWING = "showing"                          # 12
    NOTHING_KNOWN = "nothing-known"              # 13


class Because(Model):
    """The one row of the decision table that matched. `power`: why the display is wanted off
    (rows 5 to 7); `until`: when that ends by itself, the display's next due on ("Won't show at
    07:00"), None when no time is known (a hold until resumed)."""
    row: Row
    power: PowerBecause | None = None
    until: Instant | None = None


class ProblemCode(StrEnum):
    """What is wrong, closed. Central's own: a Frame's is kept with its word (`frame_status`) and in the event
    log, and never served; the house's (`HouseProblemCode`) are Home's cards."""
    # central
    HUB_UNREACHABLE = "hub-unreachable"
    WORKER_STOPPED = "worker-stopped"
    SCHEDULER_FAILING = "scheduler-failing"
    NO_INSTRUCTION = "no-instruction"            # the Node has no instruction for this screen
    CENTRAL_BLACKS = "central-blacks"            # Central's error blacks the Frame
    NO_PHOTO_PLACED = "no-photo-placed"          # an unfilled span: a photo was wanted, none placed
    PLANNING_ISSUE = "planning-issue"
    CONTINUING_PAST_LIMIT = "continuing-past-limit"
    # the Node and its port
    PI_NOT_LINKED = "pi-not-linked"
    NO_REPORT = "no-report"
    CANNOT_DRAW = "cannot-draw"
    PI_CLOCK = "pi-clock"                        # the Player has no time from Central
    PHOTO_NOT_ARRIVED = "photo-not-arrived"      # the Player has waited past its 120 s for the photo
    DARK_UNKNOWN = "dark-unknown"                # a dark code this Central's cause table lacks
    # the Player
    APP_ABSENT = "app-absent"
    APP_UNRESPONSIVE = "app-unresponsive"
    APP_DESCRIPTOR_LIMIT = "app-descriptor-limit"
    PICTURE_NOT_ON_SCREEN = "picture-not-on-screen"
    # display
    DISPLAY_DISCONNECTED = "display-disconnected"  # the Node states no screen on the Frame's HDMI port
    DISPLAY_DID_NOT_ANSWER = "display-did-not-answer"
    DISPLAY_ANOTHER_INPUT = "display-another-input"
    # photos and their library
    NO_PHOTOS = "no-photos"                      # no photo for the Frame, and none being prepared
    SOURCE_TROUBLE = "source-trouble"            # planning could not read a Scene's Photo source
    LIBRARY_NEEDS_A_LOOK = "library-needs-a-look"
    NO_LIBRARY_ANSWERS = "no-library-answers"


# The troubles of the whole house, each worded by the console (policy.py `HOUSE_PROBLEM_WORDS`).
HouseProblemCode = Annotated[Literal[
    ProblemCode.HUB_UNREACHABLE, ProblemCode.WORKER_STOPPED, ProblemCode.SCHEDULER_FAILING,
    ProblemCode.PLANNING_ISSUE, ProblemCode.NO_LIBRARY_ANSWERS, ProblemCode.SOURCE_TROUBLE],
    Field(title="HouseProblemCode")]


class NodeCause(Model):
    """A Node states it: in the Node's own section of its page, its Player's, or an HDMI port's (its
    Display's line is inside it)."""
    kind: Literal["node"] = "node"
    device_id: Identifier
    part: Literal["node", "player"] | OutputId


class CentralCause(Model):
    """Central states it of itself, on Hardware."""
    kind: Literal["central"] = "central"


class SceneCause(Model):
    """The Photos step of a Scene says it."""
    kind: Literal["scene"] = "scene"
    scene_id: Identifier


class LibraryCause(Model):
    """A photo library's connection, in Settings."""
    kind: Literal["library"] = "library"


class LightsCause(Model):
    """A room light in doubt, on House › Lights."""
    kind: Literal["lights"] = "lights"


# Where a cause is stated: what the console's Find the cause opens (owner, 2026-12-11, N3 = A). Closed; None in its
# place: nobody states a cause.
CausePlace = Annotated[NodeCause | CentralCause | SceneCause | LibraryCause | LightsCause,
                       Field(discriminator="kind", title="CausePlace")]


class Problem(Model):
    """One trouble of the whole house. `explains` names the Frames whose own state it accounts for."""
    code: HouseProblemCode
    since: Instant
    cause_at: CausePlace | None = None
    explains: tuple[Identifier, ...] = ()


class ProgressStep(StrEnum):
    """What a Frame that is Getting ready waits on."""
    INSTALL_RESTARTING = "install-restarting"
    REBOOTING = "rebooting"
    STARTING = "starting"                        # enrolled, no report yet
    WAITING_TO_START = "waiting-to-start"        # the Pi waits for Central to start its photo
    PREPARING_PHOTOS = "preparing-photos"


class Progress(Model):
    """The step, and its count when the step has one (photos prepared of those planned)."""
    step: ProgressStep
    done: Annotated[int, Field(ge=0)] | None = None
    total: Annotated[int, Field(ge=1)] | None = None


class OverrideKind(StrEnum):
    POWER_HOLD = "power-hold"
    PAUSE = "pause"                              # slice 3: a Frame holding its photo (finding F3: Showing)
    TAKEOVER = "takeover"


class Override(Model):
    """A hold, a pause or a takeover in force: which (`id`: the hold's, the pause's or the Run's),
    on which Frames, by whom (an actor, central/actor.py; None: not recorded) and until when (None:
    until it is ended by hand). `power` is a hold's; `name` a takeover's Scene's."""
    kind: OverrideKind
    id: Identifier
    frame_ids: tuple[Identifier, ...]
    power: Power | None = None
    name: str | None = None
    by: str | None = None
    started_at: Instant | None = None
    until: Instant | None = None


class Action(StrEnum):
    """An everyday action that may be asked of a Frame now (`FrameStatus.can`, slice 3); an action
    not offered is absent, never disabled. Offered per central/everyday/policy.py `stays` and
    `pause_refusal`. Never a fix: a Frame's cause and its fix are found through `cause_at` (0038, N3)."""
    SKIP = "skip"
    PREVIOUS = "previous"
    NEVER_SHOW = "never-show"
    PAUSE = "pause"


class FrameStatus(Model):
    """One Frame's status. `word` is None while the Frame is in setup (`setup` says which step);
    `since` is when this word began; `because` the row that matched; `progress` is present for
    Getting ready. `cause_at` is where the cause of Not showing, Can't tell and Needs a look is stated: the
    first layer, in the one order of fault, that states something wrong or cannot tell (None: nobody states
    one, or the word needs none)."""
    frame_id: Identifier
    word: StatusWord | None
    setup: SetupStep | None
    since: Instant
    because: Because
    progress: Progress | None = None
    override: Override | None = None
    cause_at: CausePlace | None = None
    # Slice 3: the everyday actions it offers now, sorted.
    can: tuple[Action, ...] = ()
    # Slice 3: the newest action asked of it that moved it, and whether its Player has shown it.
    asked: Asked | None = None
    # Slice 3: the photo it shows now (its Immich asset id), what Never show names; None when it
    # shows none, or when the reading did not ask what it shows.
    photo: str | None = None


class HouseStatus(Model):
    """The house word and the house's own problems, worst first. `frames`: the Frames that need a look (Not showing,
    Can't tell, Needs a look) and that no house problem explains, in the order Home lists them: the
    worst word first, then the longest, then by name."""
    word: HouseWord
    problems: tuple[Problem, ...] = ()
    frames: tuple[Identifier, ...] = ()


__all__ = ["ALL_GOOD", "GOOD", "WORST_FIRST", "Action", "Because", "CausePlace", "CentralCause", "FrameStatus",
           "HouseProblemCode", "HouseStatus", "HouseWord", "LibraryCause", "LightsCause", "NodeCause", "Override",
           "OverrideKind", "Problem", "ProblemCode", "Progress", "ProgressStep", "Row", "SceneCause", "SetupStep",
           "StatusWord"]
