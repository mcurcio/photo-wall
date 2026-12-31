"""What the console is sent about a Frame's setup by eye (decision 0048). Pure: built from the house as
the flow sees it. The console words everything; a code here is a word it looks up."""
from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from central.displays.picture import HOLD_STEPS_MAX, Hold
from central.frame_setup import drawings
from central.frame_setup.flow import (
    Answer,
    Ask,
    Part,
    Sitting,
    facts,
    is_dark,
    modelled_light,
    not_following,
)
from central.frame_setup.model import GreysSeen, House, Kind, LookSeen, ReachesSeen
from central.frame_setup.pad import Closeness
from central.frame_setup.work_out import Check
from contracts.models import Model
from contracts.room_light import RoomLightId


class SetupRefusal(StrEnum):
    """Every reason a setup's route refuses (`central/frame_setup_routes.py` says which route answers
    which)."""
    UNKNOWN_FRAME = "unknown_frame"
    FRAME_UNBOUND = "frame_unbound"
    NO_DISPLAY = "no_display"
    NO_SCREEN = "no_screen"
    SESSION_OPEN = "session_open"
    TRIAL_OPEN = "trial_open"
    LAMPS_BUSY = "lamps_busy"
    SETUP_ENDED = "setup_ended"
    STALE_SEQUENCE = "stale_sequence"
    NOT_AN_ANSWER = "not_an_answer"
    TOO_LIGHT = "too_light"
    NO_SUN = "no_sun"
    NO_DAYLIGHT = "no_daylight"
    ROOM_FIRST = "room_first"
    DISPLAY_DIMS = "display_dims"
    NOTHING_MATCHED = "nothing_matched"
    LIGHTS_REFUSED = "lights_refused"      # more lights than a Frame takes, or one removed meanwhile


HoldStep = Annotated[int, Field(ge=-HOLD_STEPS_MAX, le=HOLD_STEPS_MAX)]


# ---- Bodies ----

class SetupOpen(Model):
    """POST …/setup/open: a part's first ask."""
    part: Part


class SetupAnswer(Model):
    """POST …/setup/answer: what was pressed, for the ask the console showed (`sequence`)."""
    sitting_id: UUID
    sequence: int = Field(ge=1)
    answer: Answer


class SetupHere(Model):
    """POST …/setup/here (the open page, each second) and …/setup/stop."""
    sitting_id: UUID


class HoldChange(Model):
    """PUT …/setup/hold: steps from the picture as set up. Both 0 ends the hold."""
    brighter: HoldStep
    warmer: HoldStep


# ---- Views ----

class SetupStepView(Model):
    """A line of "Set up this Frame". `state`: to-do; done; again (the display changed since, or the
    greys stood out); guess (daylight never matched); stopped (this display can't be matched so);
    `at`: when it was last matched or looked at. `done`, `of`: lights matched of those that reach."""
    part: Part
    state: Literal["to-do", "done", "again", "guess", "stopped"]
    at: float | None = None
    done: int | None = None
    of: int | None = None


class SetupLightView(Model):
    """One room light at this Frame. `reaches`: as said (None: not said). `asked`: Home Assistant sets
    it, else a person switches it."""
    light: RoomLightId
    name: str
    on: bool
    asked: bool
    reaches: bool | None
    matched_at: float | None
    closeness: Closeness | None


class WaitingLight(Model):
    """A light the ask waits for, and what it should be (0: off; a share of full)."""
    light: RoomLightId
    name: str
    by_hand: bool
    level: float


class SittingView(Model):
    """The part under way and its one ask. `shown`: the Frame shows it and every light is as asked, so
    an answer means something. `waiting`: the lights that are not (`late`: long enough to say so)."""
    sitting_id: UUID
    sequence: int
    part: Part
    ask: Ask
    kind: Kind | None
    light: RoomLightId | None
    light_name: str | None
    low: bool
    level: float | None                 # the level `light` is asked at, a share of full
    card: int
    cards: tuple[int, ...]
    hint: str | None
    row: int
    codes: tuple[int, ...]              # the squares on the Frame, in reading order
    columns: int
    narrowed: float                     # how far a pad has closed in, 0 to 1
    closeness: Closeness | None
    left: tuple[str, ...]               # the lights still to match, by name
    shown: bool
    waiting: tuple[WaitingLight, ...]
    late: bool
    unseen: bool                        # the Frame has not shown it yet, for longer than it takes
    lease_until: float


class SetupCheckView(Model):
    """A check's last result: how far off, a share (above 0: the lights add up to more than was seen)."""
    at: float
    off: float
    failed: bool


class HoldView(Model):
    brighter: int
    warmer: int
    until: float


class SetupView(Model):
    """A Frame's setup. `ended`: in the answer that ended a part, how it ended (flow.py's words)."""
    frame_id: str
    display_name: str | None            # None: no display is known on this Frame
    dark: bool                          # dark enough outside for lamps alone
    sun_up: bool | None                 # None: the house has no place
    steps: tuple[SetupStepView, ...]
    next: Part | None
    next_light: str | None
    lights: tuple[SetupLightView, ...]
    together: SetupCheckView | None
    room: SetupCheckView | None
    unproved: bool                      # the greys come from lamps alone and lamps together, never checked
    paper_at: float | None
    sitting: SittingView | None
    hold: HoldView | None
    ended: str | None = None


def steps_of(house: House) -> tuple[SetupStepView, ...]:
    """The five lines, from what stands."""
    known = facts(house)
    worked = known.worked
    newest: dict[Kind, float] = {match.kind: match.at for match in house.matches}
    greys = [match for match in house.matches if isinstance(match.seen, GreysSeen)]
    changed = any(match.display_state for match in house.matches) and not known.has(Kind.ANCHOR)
    display_at = newest.get(Kind.BLACK)
    display = SetupStepView(part=Part.DISPLAY, at=display_at, state="to-do" if display_at is None else
                            "again" if changed else "done")
    answer = greys[-1].seen.answer if greys and isinstance(greys[-1].seen, GreysSeen) else None
    grey = SetupStepView(part=Part.GREYS, at=greys[-1].at if greys else None, state=(
        "to-do" if answer is None else "again" if answer == "some" else "stopped" if answer == "untrue" else "done"))
    holds = worked is None or worked.state.holds
    room_at = None if worked is None else worked.room_at
    room = SetupStepView(part=Part.ROOM, at=room_at or newest.get(Kind.ROOM), state=(
        "stopped" if not holds else "to-do" if room_at is None else "done"))
    reaching = [light for light in _lights(house) if light.reaches is not False]
    matched = [light for light in reaching if light.matched_at is not None]
    lights = SetupStepView(part=Part.LIGHTS, done=len(matched), of=len(reaching), at=max(
        (light.matched_at for light in matched if light.matched_at is not None), default=None), state=(
        "stopped" if not holds else "done" if reaching and len(matched) == len(reaching) else "to-do"))
    samples = () if worked is None else worked.daylight
    daylight = SetupStepView(part=Part.DAYLIGHT, at=samples[-1].at if samples else None, done=len(samples),
                             state="done" if samples else "guess")
    return display, grey, room, lights, daylight


def _lights(house: House) -> tuple[SetupLightView, ...]:
    worked = facts(house).worked
    said: dict[RoomLightId, bool] = {}
    for match in house.matches:
        if isinstance(match.seen, ReachesSeen):
            said |= dict.fromkeys(match.seen.reach, True) | dict.fromkeys(match.seen.not_reach, False)
    standing: Mapping[RoomLightId, object] = {} if worked is None else worked.standing
    out = []
    for light in house.lights.values():
        if light.fixed or light.measured:
            continue
        stands = None if worked is None or light.light not in standing else worked.standing[light.light]
        out.append(SetupLightView(light=light.light, name=light.name, on=light.on, asked=light.lamp,
                                  reaches=said.get(light.light), matched_at=None if stands is None else stands.matched_at,
                                  closeness=None if stands is None else stands.closeness))
    return tuple(out)


def next_part(house: House, steps: tuple[SetupStepView, ...]) -> Part | None:
    """What to do next, in the flow's order; daylight only while the sun is up, None when nothing is
    left now."""
    display, greys, room, lights, daylight = steps
    if display.state != "done":
        return Part.DISPLAY if display.state == "to-do" else Part.CHANGED
    if greys.state == "again":
        return Part.GREYS
    if room.state == "stopped":
        return None
    if room.state == "to-do":
        return Part.ROOM
    if lights.state == "to-do" and lights.of:
        return Part.LIGHTS
    if not any(isinstance(match.seen, LookSeen) and match.kind is Kind.PRINT for match in house.matches):
        return Part.PRINT
    by_day = house.sun is not None and house.sun[0] > 0 and modelled_light(house) is not None
    return Part.DAYLIGHT if daylight.state == "guess" and by_day else None


def sitting_view(sitting_id: UUID, sequence: int, sitting: Sitting, house: House, *, shown: bool, late: bool,
                 unseen: bool, lease_until: float) -> SittingView:
    waiting = tuple(WaitingLight(light=light.light, name=light.name, by_hand=not light.lamp,
                                 level=(sitting.lamps or {}).get(light.light, 0.0))
                    for light in not_following(sitting, house))
    codes: tuple[int, ...] = {Ask.BLACK: drawings.BLACK_CODES, Ask.WHITE: drawings.WHITE_CODES}.get(sitting.ask, ())
    light = None if sitting.light is None else house.lights.get(sitting.light)
    return SittingView(
        sitting_id=sitting_id, sequence=sequence, part=sitting.part, ask=sitting.ask, kind=sitting.kind,
        light=sitting.light, light_name=None if light is None else light.name, low=sitting.low,
        level=None if sitting.lamps is None or sitting.light is None else sitting.lamps.get(sitting.light),
        card=sitting.card, cards=sitting.hung, hint=sitting.hint, row=sitting.row, codes=codes, columns=drawings.ROW,
        narrowed=0.0 if sitting.pad is None else sitting.pad.narrowed, closeness=sitting.closeness,
        left=tuple(house.lights[light_id].name for light_id in sitting.queue if light_id in house.lights),
        shown=shown and not waiting, waiting=waiting, late=late, unseen=unseen, lease_until=lease_until)


def no_display_view(frame_id: str) -> SetupView:
    """A Frame no display is known on: nothing to set up yet."""
    return SetupView(frame_id=frame_id, display_name=None, dark=False, sun_up=None, steps=(), next=None, next_light=None,
                     lights=(), together=None, room=None, unproved=False, paper_at=None, sitting=None, hold=None)


def setup_view(frame_id: str, display_name: str | None, house: House, *, sitting: SittingView | None,
               hold: Hold | None, ended: str | None = None) -> SetupView:
    known = facts(house)
    worked, steps = known.worked, steps_of(house)
    lights = _lights(house)
    following = next_part(house, steps)
    unmatched = [light for light in lights if light.reaches is not False and light.matched_at is None]
    prints = [match.at for match in house.matches if match.kind is Kind.PRINT]

    def check(found: Check | None) -> SetupCheckView | None:
        return None if found is None else SetupCheckView(at=found.at, off=found.off, failed=found.failed)

    return SetupView(
        frame_id=frame_id, display_name=display_name, dark=is_dark(house),
        sun_up=None if house.sun is None else house.sun[0] > 0, steps=steps, next=following,
        next_light=unmatched[0].name if following is Part.LIGHTS and unmatched else None, lights=lights,
        together=None if worked is None else check(worked.together), room=None if worked is None else check(worked.room),
        unproved=worked is not None and worked.state.unchecked, paper_at=prints[-1] if prints else None, sitting=sitting,
        hold=None if hold is None or hold.until <= house.now else HoldView(
            brighter=hold.brighter, warmer=hold.warmer, until=hold.until), ended=ended)


__all__ = ["HoldChange", "HoldView", "SetupAnswer", "SetupCheckView", "SetupHere", "SetupLightView", "SetupOpen",
           "SetupRefusal",           "SetupStepView", "SetupView", "SittingView", "WaitingLight", "next_part", "no_display_view", "setup_view", "sitting_view",
           "steps_of"]
