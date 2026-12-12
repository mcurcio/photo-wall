"""A Frame's status: the decision table, the cause table and the house word (decision 0036), their
one home. Pure: every fact is an argument (ports.py), judged by its owner before it gets here; this
module only chooses which fact speaks first and what it means for the Frame.

- **The decision table** is `ROWS`, in order; the first row that matches wins (`frame_status`).
  The record's thirteen rows, and one it lacked: a black Frame nothing is to play on (`_nothing_wanted`).
- **What the layers state** decides the word (decision 0038, step 7): whether Central reaches the Node
  (`hearing`), its Player's word (`player`) and its HDMI port's (`port`). Whether a Frame is showing is
  contracts/layers.py `frame_showing`'s, the rule every reader of the Node uses, and what the Player
  last reported of a Frame counts only while it is Running. A silent session decides no word.
- **The cause table** is `CAUSES`: every code of contracts/node_faults.py (every `PlayerReason`'s
  among them) the wall can go dark by, to a word, its problem and who states it. A test holds it exhaustive.
- **Where a cause is stated** (what Find the cause opens) is `cause_at`: who states each problem
  (`StatedBy`: on the cause's row, else in `STATED_BY`), with the Frame's own ids.
- **Since when** belongs to the word, never to its cause: a Frame's status keeps the `since` of its
  kept row while its word (or setup step) stands, whatever row or problem holds it now; another word
  begins at `now`, when Central first composes it.
- **A Frame's problem** is Central's own: what its status is kept by (`Composed.key`) and the event log says.
  What is served is the word, since when, and where the cause is stated (owner, 2026-12-11, N3 = A).
- **The house word** is `house_status`.

The limits: `SILENT_AFTER_SECONDS` (contracts/liveness.py), how long a Player that just enrolled may take
to say anything (rows 3 and 10); `CONTINUATION_LIMIT_SECONDS` for row 11 (finding O3).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from central.central_errors.views import FrameImpeded
from central.content_catalog.boot_policy import install_restarting
from central.displays.model import Readiness
from central.everyday.model import Asked, SkipKind
from central.everyday.policy import (
    asked_state,
    pause_refusal,
    photo_of,
    showing_at,
    stays,
    the_shared_instant,
    unseen_covers,
)
from central.everyday.ports import FrameFacts as EverydayFacts
from central.everyday.ports import frame_facts
from central.frame_status.model import (
    ALL_GOOD,
    GOOD,
    WORST_FIRST,
    Action,
    Because,
    CausePlace,
    CentralCause,
    FrameStatus,
    HouseStatus,
    HouseWord,
    LibraryCause,
    LightsCause,
    NodeCause,
    Problem,
    ProblemCode,
    Progress,
    ProgressStep,
    Row,
    SceneCause,
    SetupStep,
    StatusWord,
)
from central.frame_status.ports import FrameFacts, HouseFacts, KeptStatus, StatusKey
from central.planning_codes import SOURCE_PLANNING_CODES, centrals_own
from contracts.fault_order import FaultLayer
from contracts.layers import PlayerReason, PlayerWord, PortConnection, PortReason, frame_showing
from contracts.liveness import SILENT_AFTER_SECONDS
from contracts.node_faults import PLAYER_REASON_CODES
from contracts.node_output import Power, PowerResult

# Row 11: how long a Frame may play Central's continuation before it needs a look (O3: to tune).
CONTINUATION_LIMIT_SECONDS: Final = 3600.0

_SETUP: Final[Mapping[Readiness, SetupStep]] = MappingProxyType({
    Readiness.UNBOUND: SetupStep.NEEDS_A_PI, Readiness.DISPLAY_CHANGED: SetupStep.DISPLAY_CHANGED,
    Readiness.POSITION_NEEDED: SetupStep.CHECK_POSITION})
_HUB_PROBLEMS: Final[Mapping[str, ProblemCode]] = MappingProxyType({
    "unreachable": ProblemCode.HUB_UNREACHABLE, "worker_stopped": ProblemCode.WORKER_STOPPED})
# Row 7: the power results after which the display is not dark on purpose (central/why/explain.py's
# Resting rule judges; this names each as a problem).
DISPLAY_PROBLEMS: Final[Mapping[PowerResult, ProblemCode]] = MappingProxyType({
    PowerResult.DID_NOT_ANSWER: ProblemCode.DISPLAY_DID_NOT_ANSWER,
    PowerResult.ANOTHER_INPUT: ProblemCode.DISPLAY_ANOTHER_INPUT})
class StatedBy(StrEnum):
    """Who states a problem: the Frame's Node (of itself, of its Player, of the Frame's HDMI port or its
    Display), Central, the Scene's Photos step, the photo library or the room lights."""
    NODE = "node"
    PLAYER = "player"
    PORT = "port"
    CENTRAL = "central"
    SCENE = "scene"
    LIBRARY = "library"
    LIGHTS = "lights"
    NOBODY = "nobody"


# Who states each problem no row of the cause table raises. Three more depend on the facts: NO_REPORT
# and PICTURE_NOT_ON_SCREEN (`_stated_by`), and PLANNING_ISSUE (`_trouble_while_showing`).
STATED_BY: Final[Mapping[ProblemCode, StatedBy]] = MappingProxyType({
    ProblemCode.HUB_UNREACHABLE: StatedBy.CENTRAL, ProblemCode.WORKER_STOPPED: StatedBy.CENTRAL,
    ProblemCode.SCHEDULER_FAILING: StatedBy.CENTRAL, ProblemCode.CONTINUING_PAST_LIMIT: StatedBy.CENTRAL,
    ProblemCode.CENTRAL_BLACKS: StatedBy.LIGHTS,
    ProblemCode.PI_NOT_LINKED: StatedBy.NODE,
    ProblemCode.DISPLAY_DISCONNECTED: StatedBy.PORT, ProblemCode.DISPLAY_DID_NOT_ANSWER: StatedBy.PORT,
    ProblemCode.DISPLAY_ANOTHER_INPUT: StatedBy.PORT,
    ProblemCode.NO_PHOTO_PLACED: StatedBy.SCENE, ProblemCode.SOURCE_TROUBLE: StatedBy.SCENE,
    ProblemCode.LIBRARY_NEEDS_A_LOOK: StatedBy.LIBRARY, ProblemCode.NO_LIBRARY_ANSWERS: StatedBy.LIBRARY})
# A picture that is not on screen, no cause known yet: whose statement explains it first.
_AT_FAULT: Final[Mapping[FaultLayer, StatedBy]] = MappingProxyType({
    FaultLayer.NODE: StatedBy.PLAYER, FaultLayer.PLAYER: StatedBy.PLAYER,
    FaultLayer.PORT: StatedBy.PORT, FaultLayer.DISPLAY: StatedBy.PORT, FaultLayer.FRAME: StatedBy.PORT})


@dataclass(frozen=True, slots=True)
class Cause:
    """One row of the cause table. `preparing`: Getting ready while photos are being prepared for
    the Frame, else this row's word and problem; `progress`: the step of a cause that ends by
    itself (its word is Getting ready and it has no problem). `stated_by`: who states its problem."""
    word: StatusWord
    code: ProblemCode | None = None
    stated_by: StatedBy = StatedBy.NOBODY
    preparing: bool = False
    progress: ProgressStep | None = None


# A dark code this Central's table lacks (a newer Node's), and one that says nobody knows why: dark all the same.
UNKNOWN_CAUSE: Final = Cause(StatusWord.NOT_SHOWING, ProblemCode.DARK_UNKNOWN)
_NO_INSTRUCTION: Final = Cause(StatusWord.NOT_SHOWING, ProblemCode.NO_INSTRUCTION, StatedBy.CENTRAL)
# Every code of the catalogue the wall goes dark by; the two that never tint it have no row.
CAUSES: Final[Mapping[str, Cause]] = MappingProxyType({
    "app_absent": Cause(StatusWord.NOT_SHOWING, ProblemCode.APP_ABSENT, StatedBy.PLAYER),
    "app_unresponsive": Cause(StatusWord.NOT_SHOWING, ProblemCode.APP_UNRESPONSIVE, StatedBy.PLAYER),
    "app_descriptor_limit": Cause(StatusWord.NOT_SHOWING, ProblemCode.APP_DESCRIPTOR_LIMIT, StatedBy.PLAYER),
    PLAYER_REASON_CODES[PlayerReason.PLAYER_CANNOT_DRAW]: Cause(
        StatusWord.NOT_SHOWING, ProblemCode.CANNOT_DRAW, StatedBy.PLAYER),
    PLAYER_REASON_CODES[PlayerReason.PHOTO_CANNOT_BE_DRAWN]: Cause(
        StatusWord.NOT_SHOWING, ProblemCode.CANNOT_DRAW, StatedBy.PORT),
    # The port has not heard which Player draws: the Player's, never Central's, and the port's line says it.
    "screen_not_told": Cause(StatusWord.NOT_SHOWING, ProblemCode.APP_ABSENT, StatedBy.PORT),
    "no_frame_placed": _NO_INSTRUCTION,
    PLAYER_REASON_CODES[PlayerReason.NO_PLAN]: _NO_INSTRUCTION,
    PLAYER_REASON_CODES[PlayerReason.NO_TIME]: Cause(StatusWord.NOT_SHOWING, ProblemCode.PI_CLOCK, StatedBy.PORT),
    PLAYER_REASON_CODES[PlayerReason.WAITING_TO_START]: Cause(StatusWord.GETTING_READY, progress=ProgressStep.WAITING_TO_START),
    PLAYER_REASON_CODES[PlayerReason.PHOTO_NOT_ARRIVED]: Cause(
        StatusWord.NOT_SHOWING, ProblemCode.PHOTO_NOT_ARRIVED, StatedBy.PORT),
    PLAYER_REASON_CODES[PlayerReason.NO_PHOTO_FOR_IT]: Cause(
        StatusWord.NEEDS_A_LOOK, ProblemCode.NO_PHOTOS, StatedBy.SCENE, preparing=True),
    "nothing_to_show": UNKNOWN_CAUSE,
})
_STOPPED_CODE: Final = "app_absent"      # the code of a Player that has stopped
# A Player whose software could not be prepared: the Node's start failed, and the Node states it
# (contracts/fault_order.py `_player`), with its numbers and Reboot.
_UNPREPARED: Final = Cause(StatusWord.NOT_SHOWING, ProblemCode.APP_ABSENT, StatedBy.NODE)


@dataclass(frozen=True, slots=True)
class _Trouble:
    """What is wrong with a Frame. `stated_by`: who states it, where the problem's code alone does not say
    (`STATED_BY`); `scene_id`: the Scene it names (None: the one playing on the Frame)."""
    code: ProblemCode
    stated_by: StatedBy | None = None
    scene_id: str | None = None


@dataclass(frozen=True, slots=True)
class _Found:
    """What a matching row says."""
    word: StatusWord | None
    because: Because
    setup: SetupStep | None = None
    trouble: _Trouble | None = None
    progress: Progress | None = None


_RowRule = Callable[[FrameFacts, HouseFacts, float], _Found | None]


# --- Where a cause is stated ------------------------------------------------------------------------

def _stated_by(trouble: _Trouble, facts: FrameFacts) -> StatedBy:
    """Who states `trouble`: its own row's word for it, else its code's, else what the Frame's facts say."""
    if trouble.stated_by is not None:
        return trouble.stated_by
    if trouble.code is ProblemCode.PICTURE_NOT_ON_SCREEN:
        return StatedBy.NOBODY if facts.at_fault is None else _AT_FAULT[facts.at_fault]
    if trouble.code is ProblemCode.NO_REPORT:
        # No word of its Player (the Node states none, or nothing of it is known): the Node's to say.
        if facts.player is None:
            return StatedBy.NODE
        return StatedBy.NOBODY if facts.player is PlayerWord.RUNNING else StatedBy.PLAYER
    return STATED_BY[trouble.code]


def _place(by: StatedBy, *, device_id: str | None = None, output_id: str | None = None,
           scene_id: str | None = None) -> CausePlace | None:
    """The place `by` states its causes at. A Scene not known is Central's to say; a Node or a port not
    known states nothing."""
    if by is StatedBy.CENTRAL or (by is StatedBy.SCENE and scene_id is None):
        return CentralCause()
    if by is StatedBy.SCENE:
        return SceneCause(scene_id=scene_id)
    if by is StatedBy.LIBRARY:
        return LibraryCause()
    if by is StatedBy.LIGHTS:
        return LightsCause()
    part = {StatedBy.NODE: "node", StatedBy.PLAYER: "player", StatedBy.PORT: output_id}.get(by)
    return None if part is None or device_id is None else NodeCause(device_id=device_id, part=part)


def cause_at(facts: FrameFacts, found: _Found) -> CausePlace | None:
    """Where the Frame's cause is stated: the first layer, in the one order of fault, that states something
    wrong or cannot tell. None: the word has no cause, or nobody states one."""
    trouble = found.trouble
    if trouble is None:
        return None
    return _place(_stated_by(trouble, facts), device_id=facts.device_id, output_id=facts.output_id,
                  scene_id=trouble.scene_id if trouble.scene_id is not None else facts.scene_id)


# --- The rows ---------------------------------------------------------------------------------------

def _setup(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """1: the Frame is not set up."""
    step = _SETUP.get(facts.readiness)
    return None if step is None else _Found(None, Because(row=Row.SETUP), setup=step)


def _central_cant_hear(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """2: Central's hub is unreachable or its worker stopped."""
    code = _HUB_PROBLEMS.get(house.hub.state)
    if code is None:
        return None
    return _Found(StatusWord.CANT_TELL, Because(row=Row.CENTRAL_CANT_HEAR), trouble=_Trouble(code))


def rebooting(facts: FrameFacts) -> bool:
    """Whether a reboot of the Frame's Pi is in progress, as its owner judged it."""
    return facts.on_the_way.rebooting


def installing(facts: FrameFacts, now: float) -> bool:
    """Whether an install is restarting the Frame's Pi, by its owner's rule (central/content_catalog/
    boot_policy.py `install_restarting`). While it is still downloading, the rows below speak."""
    way = facts.on_the_way
    return install_restarting(way.install, way.install_since, now, allowed=way.restart_allowed_seconds)


def _just_enrolled(facts: FrameFacts, now: float) -> bool:
    """Whether the Frame's Player enrolled so lately that it may still have said nothing."""
    return facts.hearing is not None and now - facts.hearing.enrolled_at <= SILENT_AFTER_SECONDS


def _nothing_said(facts: FrameFacts) -> bool:
    """Whether nothing is said of the Frame yet: no picture, no dark code, and no dead Player."""
    return (facts.picture is None and facts.dark is None
            and facts.player not in (PlayerWord.STOPPED, PlayerWord.NOT_RESPONDING))


def _on_the_way(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """3: a reboot of its Node or an install's restart is in progress (each for a limited time), its
    Player is starting up, or the Player enrolled just now and nothing is said yet."""
    if installing(facts, now):
        step = ProgressStep.INSTALL_RESTARTING
    elif rebooting(facts):
        step = ProgressStep.REBOOTING
    elif facts.player is PlayerWord.STARTING_UP or (_just_enrolled(facts, now) and _nothing_said(facts)):
        step = ProgressStep.STARTING
    else:
        return None
    return _Found(StatusWord.GETTING_READY, Because(row=Row.ON_THE_WAY), progress=Progress(step=step))


def _pi_not_heard(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """4: Central does not reach its Node (central/fleet/node_bus_presence.py `node_reach`), at once: its
    link is down, or its bus could not be read. Never "network": Central cannot tell a dead Node from a
    pulled cable. A Node nobody looked at yet is not this row's: nothing is known of its Frames (13)."""
    if facts.hearing is None or facts.hearing.reach != "offline":
        return None
    return _Found(StatusWord.CANT_TELL, Because(row=Row.PI_NOT_HEARD), trouble=_Trouble(ProblemCode.PI_NOT_LINKED))


def _wanted_off(facts: FrameFacts) -> bool:
    return facts.power is not None and facts.power.wanted is Power.OFF


def _off_and_carried_out(facts: FrameFacts) -> bool:
    return _wanted_off(facts) and facts.power.resting


def _did_not_go_off(facts: FrameFacts) -> bool:
    """Its display should be off, and it did not answer or shows another input."""
    return _wanted_off(facts) and not facts.power.resting and facts.power.result in DISPLAY_PROBLEMS


def _wrong_while_on(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """What rows 8 to 10 find wrong (a cause that ends by itself is not wrong)."""
    for rule in (_dark, _central_blacks, _not_on_screen):
        found = rule(facts, house, now)
        if found is not None:
            return found if found.trouble is not None else None
    return None


def _resting(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """5: its display should be off and the Node carried that out, or its HDMI port states it is off on
    purpose (before Central heard the result, and in the seconds a screen needs to turn on), and nothing
    in rows 8 to 10 is wrong. A display that did not answer is row 7's, whatever the port states."""
    off = _off_and_carried_out(facts) or (facts.port_off and not _did_not_go_off(facts))
    if not off or _wrong_while_on(facts, house, now) is not None:
        return None
    if not _wanted_off(facts):
        return _Found(StatusWord.RESTING, Because(row=Row.RESTING))
    return _Found(StatusWord.RESTING, Because(row=Row.RESTING, power=facts.power.because, until=facts.power.due_on_at))


def _wont_show(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """6 (finding F1): its display should be off and the Node carried that out, or its port has no screen
    (a display that is gone carries nothing out), and something in rows 8 to 10 is wrong: Needs a
    look until the display is next due on, when rows 8 to 10 say Not showing."""
    gone = _wanted_off(facts) and _unplugged(facts)
    wrong = _wrong_while_on(facts, house, now) if gone or _off_and_carried_out(facts) else None
    if wrong is None:
        return None
    return _Found(StatusWord.NEEDS_A_LOOK, trouble=wrong.trouble,
                  because=Because(row=Row.WONT_SHOW, power=facts.power.because, until=facts.power.due_on_at))


def _display_stayed_on(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """7: its display should be off and the display did not answer, or shows another input."""
    if not _did_not_go_off(facts):
        return None
    power = facts.power
    return _Found(StatusWord.NEEDS_A_LOOK, Because(row=Row.DISPLAY_STAYED_ON, power=power.because, until=power.due_on_at),
                  trouble=_Trouble(DISPLAY_PROBLEMS[power.result]))


def preparing(facts: FrameFacts) -> bool:
    """Whether photos are being prepared for the Frame: its Player's plan holds photos for it, not
    all are prepared yet and none failed."""
    held = facts.preparation
    return held is not None and held.planned > 0 and held.prepared < held.planned and held.failed == 0


def _preparing_photos(facts: FrameFacts, because: Because) -> _Found:
    return _Found(StatusWord.GETTING_READY, because, progress=Progress(
        step=ProgressStep.PREPARING_PHOTOS, done=facts.preparation.prepared, total=facts.preparation.planned))


def _unplugged(facts: FrameFacts) -> bool:
    return facts.port is PortConnection.DISCONNECTED


def _dark(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """8: what the Node's layers state leaves the screen dark: a stopped Player, whatever else is said;
    then the code the wall shows, by cause (`CAUSES`); then a port with no screen on it."""
    stopped = facts.player is PlayerWord.STOPPED
    code = _STOPPED_CODE if stopped else facts.dark
    because = Because(row=Row.DARK)
    if code is None:
        return None if not _unplugged(facts) else _Found(
            StatusWord.NOT_SHOWING, because, trouble=_Trouble(ProblemCode.DISPLAY_DISCONNECTED))
    cause = _UNPREPARED if stopped and facts.player_unprepared else CAUSES.get(code, UNKNOWN_CAUSE)
    if cause.preparing and preparing(facts):
        return _preparing_photos(facts, because)
    if cause.code is None:
        return _Found(cause.word, because, progress=None if cause.progress is None else Progress(step=cause.progress))
    return _Found(cause.word, because, trouble=_Trouble(cause.code, stated_by=cause.stated_by))


def _central_blacks(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """9: Central blacks the Frame (its impediment, as its running Player says: an ended run cannot take
    its report back)."""
    if facts.player is not PlayerWord.RUNNING or not isinstance(facts.impediment, FrameImpeded):
        return None
    return _Found(StatusWord.NOT_SHOWING, Because(row=Row.CENTRAL_BLACKS), trouble=_Trouble(ProblemCode.CENTRAL_BLACKS))


def _reports_black(facts: FrameFacts) -> bool:
    """Whether its running Player reports that the Frame's picture is not on screen."""
    return facts.player is PlayerWord.RUNNING and facts.picture is not None and not facts.picture.showing


def _nothing_wanted(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """10, as built: the Frame report says no picture is on screen, the Node's statements name nothing
    wrong, and nothing is to play on the Frame now (no Scene targets it, or its Scene blacks it):
    dark on purpose, so Resting."""
    if not _reports_black(facts) or facts.wanted:
        return None
    return _Found(StatusWord.RESTING, Because(row=Row.NOTHING_WANTED))


def _not_on_screen(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """10: the Frame report says its picture is not on screen while one is to play, with no cause stated
    yet: Getting ready while its Player only just enrolled or its photos are being prepared, else Not showing."""
    if not _reports_black(facts) or not facts.wanted:
        return None
    because = Because(row=Row.NOT_ON_SCREEN)
    if _just_enrolled(facts, now):
        return _Found(StatusWord.GETTING_READY, because, progress=Progress(step=ProgressStep.STARTING))
    if preparing(facts):
        return _preparing_photos(facts, because)
    return _Found(StatusWord.NOT_SHOWING, because, trouble=_Trouble(ProblemCode.PICTURE_NOT_ON_SCREEN))


def _planning_problem(code: str) -> ProblemCode:
    return ProblemCode.SOURCE_TROUBLE if code in SOURCE_PLANNING_CODES else ProblemCode.PLANNING_ISSUE


def _trouble_while_showing(facts: FrameFacts, now: float) -> _Trouble | None:
    """Row 11's causes, the first that holds: no photo could be placed, a planning issue, a source's
    connection needs a look, Central's continuation played past the limit. The Node's own health is
    never one: its photos play, and Hardware says it."""
    if facts.unfilled:
        return _Trouble(ProblemCode.NO_PHOTO_PLACED)
    if facts.planning:
        issue = facts.planning[0]
        return _Trouble(_planning_problem(issue.code),
                        stated_by=StatedBy.CENTRAL if centrals_own(issue.code) else StatedBy.SCENE,
                        scene_id=issue.scene_id)
    if facts.sources:
        return _Trouble(ProblemCode.LIBRARY_NEEDS_A_LOOK)
    continuing = None if facts.picture is None else facts.picture.continuing_since
    if continuing is not None and now - continuing > CONTINUATION_LIMIT_SECONDS:
        return _Trouble(ProblemCode.CONTINUING_PAST_LIMIT)
    return None


def _is_showing(facts: FrameFacts) -> bool:
    return frame_showing(None if facts.picture is None else facts.picture.showing,
                         player=facts.player, port=facts.port,
                         why_nothing=PortReason.OFF_ON_PURPOSE if facts.port_off else None) is True


def _showing_with_trouble(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """11: showing, and something needs a look."""
    if not _is_showing(facts):
        return None
    trouble = _trouble_while_showing(facts, now)
    if trouble is None:
        return None
    return _Found(StatusWord.NEEDS_A_LOOK, Because(row=Row.SHOWING_WITH_TROUBLE), trouble=trouble)


def _showing(facts: FrameFacts, house: HouseFacts, now: float) -> _Found | None:
    """12: showing for Central's generation. A paused Frame is here (finding F3)."""
    if not _is_showing(facts):
        return None
    return _Found(StatusWord.SHOWING, Because(row=Row.SHOWING))


def _nothing_known(facts: FrameFacts, house: HouseFacts, now: float) -> _Found:
    """13: nothing above. It never begins at the last report: every report would move it."""
    return _Found(StatusWord.CANT_TELL, Because(row=Row.NOTHING_KNOWN), trouble=_Trouble(ProblemCode.NO_REPORT))


# The decision table: first match wins. The last row always matches.
ROWS: Final[tuple[tuple[Row, _RowRule], ...]] = (
    (Row.SETUP, _setup),
    (Row.CENTRAL_CANT_HEAR, _central_cant_hear),
    (Row.ON_THE_WAY, _on_the_way),
    (Row.PI_NOT_HEARD, _pi_not_heard),
    (Row.RESTING, _resting),
    (Row.WONT_SHOW, _wont_show),
    (Row.DISPLAY_STAYED_ON, _display_stayed_on),
    (Row.DARK, _dark),
    (Row.CENTRAL_BLACKS, _central_blacks),
    (Row.NOTHING_WANTED, _nothing_wanted),
    (Row.NOT_ON_SCREEN, _not_on_screen),
    (Row.SHOWING_WITH_TROUBLE, _showing_with_trouble),
    (Row.SHOWING, _showing),
    (Row.NOTHING_KNOWN, _nothing_known),
)


@dataclass(frozen=True, slots=True)
class Composed:
    """A Frame's status as served, and the key it is kept by."""
    status: FrameStatus
    key: StatusKey


def everyday_facts(facts: FrameFacts, house: HouseFacts, now: float,
                   setup: SetupStep | None) -> EverydayFacts | None:
    """The Frame as the everyday rules read it (central/everyday/ports.py `FrameFacts`), each
    judgement Frame status's own: set up (no setup step), answering (Central reaches its Node, its
    Player states that it is Running, and its Frame report does not say it plays Central's
    continuation: each layer's own word, decision 0038; no silence is judged here), resting (its
    display wanted off now) and paused (a pause is its override). None when the reading did not ask
    what it shows."""
    if facts.showing is None:
        return None
    hearing = facts.hearing
    answering = (facts.device_id is not None and hearing is not None and hearing.reach == "online"
                 and facts.player is PlayerWord.RUNNING
                 and (facts.picture is None or facts.picture.continuing_since is None))
    return frame_facts(
        facts.frame_id, facts.showing, set_up=setup is None, answering=answering,
        resting=_wanted_off(facts), paused=facts.paused,
        unseen=unseen_covers(facts.showing.recent, facts.showing.presented, now))


def showing_photo(facts: FrameFacts, house: HouseFacts, now: float, setup: SetupStep | None) -> str | None:
    """The photo the Frame shows now (central/everyday/policy.py `showing_at`, its Immich asset id):
    what Never show names, and the one test of whether it is offered. None in setup, when it shows
    none, or when the reading did not ask what it shows."""
    found = everyday_facts(facts, house, now, setup)
    if found is None or setup is not None:
        return None
    return photo_of(showing_at(found.layers, now))


def actions(facts: FrameFacts, house: HouseFacts, setup: SetupStep | None, now: float) -> tuple[Action, ...]:
    """The everyday actions the Frame offers now, sorted (slice 3): Skip and Previous where it would
    move (central/everyday/policy.py `stays`, the one home of who moves, at the instant a request now
    would move it), Pause where it would be paused (`pause_refusal`, the one home of who may pause:
    never on a video), and Never show while it shows a photo. Nothing in setup, or when the reading did
    not ask what it shows. Never a fix: Restart Player and Reboot the Node are on the Node's page alone
    (decision 0038)."""
    found = everyday_facts(facts, house, now, setup)
    if found is None or setup is not None:
        return ()
    at = the_shared_instant(now)
    offered = [action for action, kind in ((Action.SKIP, SkipKind.NEXT), (Action.PREVIOUS, SkipKind.PREVIOUS))
               if stays(found, kind, at, now=now) is None]
    if pause_refusal(found, at, seen_at=now) is None:
        offered.append(Action.PAUSE)
    if photo_of(showing_at(found.layers, now)) is not None:
        offered.append(Action.NEVER_SHOW)
    return tuple(sorted(offered))


def asked(facts: FrameFacts, now: float) -> Asked | None:
    """The newest action asked of the Frame that moved it, while it is reported (`AskFact.until`),
    and where it stands (central/everyday/policy.py `asked_state`)."""
    fact = None if facts.showing is None else facts.showing.asked
    if fact is None or now >= fact.until:
        return None
    return Asked(action=fact.action, request_id=fact.request_id, at=fact.at,
                 state=asked_state(fact.at, fact.presented_at, now))


def frame_status(facts: FrameFacts, house: HouseFacts, now: float, kept: KeptStatus | None = None) -> Composed:
    """The Frame's status at Central's `now`: the first matching row of `ROWS`. `kept` is its kept
    row (None: none): while its word and setup step are the composed ones, its `since` stands (the
    "since when" rule above)."""
    found = next(found for _, rule in ROWS if (found := rule(facts, house, now)) is not None)
    stands = kept is not None and (kept.key.word, kept.key.setup) == (found.word, found.setup)
    return Composed(
        FrameStatus(frame_id=facts.frame_id, word=found.word, setup=found.setup, since=kept.since if stands else now,
                    because=found.because, progress=found.progress, override=facts.override,
                    cause_at=cause_at(facts, found), can=actions(facts, house, found.setup, now),
                    asked=asked(facts, now), photo=showing_photo(facts, house, now, found.setup)),
        StatusKey(word=found.word, setup=found.setup, row=found.because.row,
                  problem=None if found.trouble is None else found.trouble.code))


# --- The house ----------------------------------------------------------------------------------------

# The word each house problem speaks for the house.
HOUSE_PROBLEM_WORDS: Final[Mapping[ProblemCode, StatusWord]] = MappingProxyType({
    ProblemCode.HUB_UNREACHABLE: StatusWord.CANT_TELL, ProblemCode.WORKER_STOPPED: StatusWord.CANT_TELL,
    ProblemCode.NO_LIBRARY_ANSWERS: StatusWord.NEEDS_A_LOOK, ProblemCode.SCHEDULER_FAILING: StatusWord.NEEDS_A_LOOK,
    ProblemCode.PLANNING_ISSUE: StatusWord.NEEDS_A_LOOK, ProblemCode.SOURCE_TROUBLE: StatusWord.NEEDS_A_LOOK})


def _rank(word: StatusWord) -> int:
    return WORST_FIRST.index(word)


def _earliest(times: Sequence[float | None], now: float) -> float:
    return min((at for at in times if at is not None), default=now)


def house_problems(house: HouseFacts, frames: Sequence[FrameStatus], now: float) -> tuple[Problem, ...]:
    """The house's own problems, each with the Frames it explains: the hub (row 2); no library connection
    answers (every connection needs a look); Central's scheduler failing; each planning issue that names no
    Frame."""
    found: list[Problem] = []
    hub = _HUB_PROBLEMS.get(house.hub.state)
    if hub is not None:
        explained = [each for each in frames if each.because.row is Row.CENTRAL_CANT_HEAR]
        found.append(Problem(code=hub, since=_earliest([house.hub.since, *(each.since for each in explained)], now),
                             cause_at=_place(STATED_BY[hub]), explains=tuple(each.frame_id for each in explained)))
    if house.library_count > 0 and len(house.libraries) == house.library_count:
        found.append(Problem(code=ProblemCode.NO_LIBRARY_ANSWERS, since=min(each.since for each in house.libraries),
                             cause_at=_place(STATED_BY[ProblemCode.NO_LIBRARY_ANSWERS]), explains=tuple(
                                 each.frame_id for each in frames if isinstance(each.cause_at, LibraryCause))))
    if house.failing_steps:
        found.append(Problem(code=ProblemCode.SCHEDULER_FAILING, since=_earliest(house.failing_steps, now),
                             cause_at=_place(STATED_BY[ProblemCode.SCHEDULER_FAILING])))
    # One trouble is one card: the Planner's codes grouped by the problem they make and the place it leads to.
    grouped: dict[tuple[ProblemCode, str | None], list[float]] = {}
    for each in house.planning:
        grouped.setdefault((_planning_problem(each.code), each.scene_id), []).append(each.since)
    for (code, scene), sinces in sorted(grouped.items(), key=lambda item: (item[0][0].value, item[0][1] or "")):
        found.append(Problem(code=code, since=_earliest(sinces, now),
                             cause_at=_place(StatedBy.SCENE, scene_id=scene)))        # no Scene named: Central says it
    return tuple(found)


# The words of a Frame that needs a look: what Home lists and Find the cause is offered for.
NEEDS_ATTENTION: Final[frozenset[StatusWord]] = frozenset({
    StatusWord.NOT_SHOWING, StatusWord.CANT_TELL, StatusWord.NEEDS_A_LOOK})


def house_status(frames: Sequence[FrameStatus], house: HouseFacts, now: float,
                 names: Mapping[str, str]) -> HouseStatus:
    """The house word, the house's problems and the Frames Home lists. The word is the worst of the Frames'
    words and the house problems' by the design language's order, All good when each is Showing or Resting; a
    Frame in setup does not count. The problems are worst first by the word each speaks, then the longest.
    The Frames are those that need a look and that no house problem explains (the hub going down is one
    problem, not one per Frame): the worst word first, then the longest, then by name (`names`, by Frame id)."""
    own = house_problems(house, frames, now)
    explained = {frame_id for problem in own for frame_id in problem.explains}
    words = [each.word for each in frames if each.word is not None]
    words.extend(HOUSE_PROBLEM_WORDS[problem.code] for problem in own)
    worst = min(words, key=_rank, default=None)
    word: HouseWord = ALL_GOOD if worst is None or worst in GOOD else worst
    ranked = sorted(own, key=lambda each: (_rank(HOUSE_PROBLEM_WORDS[each.code]), each.since))
    listed = sorted((each for each in frames if each.word in NEEDS_ATTENTION and each.frame_id not in explained),
                    key=lambda each: (_rank(each.word), each.since, names.get(each.frame_id, ""), each.frame_id))
    return HouseStatus(word=word, problems=tuple(ranked), frames=tuple(each.frame_id for each in listed))


__all__ = ["CAUSES", "CONTINUATION_LIMIT_SECONDS", "DISPLAY_PROBLEMS", "HOUSE_PROBLEM_WORDS", "NEEDS_ATTENTION",
           "ROWS", "STATED_BY", "UNKNOWN_CAUSE", "Cause", "Composed", "StatedBy", "actions", "asked", "cause_at",
           "everyday_facts", "frame_status", "house_problems", "house_status", "installing", "preparing", "rebooting",
           "showing_photo"]
