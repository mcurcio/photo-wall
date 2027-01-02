"""What the console is sent about a Frame's setup by eye (decisions 0048, 0066). Pure: built from the house
as the flow sees it and the setup file. A step comes with its words, buttons and sample pictures filled in;
a state, an ending or a refusal is a code the console words."""
from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import Field

from central.frame_setup.facts import Standing, facts, first_due, lacks, standings
from central.frame_setup.flow import (
    Answer,
    LampMoved,
    Sitting,
    can_restart,
    can_skip,
    not_following,
    step_of,
)
from central.frame_setup.model import House, LightChanges, LineSaid, SettingsSeen, reach_said
from central.frame_setup.pad import Closeness
from central.frame_setup.samples import Sketch, sketch
from central.frame_setup.setup_file import Cause, SetupFile, controls_of, filled
from central.frame_setup.tools import (
    ENDINGS,
    FIRST_EVENING,
    STEPS,
    TOOLS,
    Control,
    Group,
    Needs,
    StepId,
    ToolId,
)
from contracts.models import Model
from contracts.node_kept_pictures import HOLD_STEPS_MAX, Hold
from contracts.room_light import RoomLightId


class SetupRefusal(StrEnum):
    """Every reason a setup's route refuses (`central/frame_setup_routes.py` says which route answers
    which)."""
    UNKNOWN_FRAME = "unknown_frame"
    FRAME_UNBOUND = "frame_unbound"
    NO_DISPLAY = "no_display"
    NO_SCREEN = "no_screen"
    SESSION_OPEN = "session_open"
    SETUP_OPEN = "setup_open"
    TRIAL_OPEN = "trial_open"
    LAMPS_BUSY = "lamps_busy"
    SETUP_ENDED = "setup_ended"
    STALE_SEQUENCE = "stale_sequence"
    NOT_AN_ANSWER = "not_an_answer"
    TOO_LIGHT = "too_light"
    NO_SUN = "no_sun"
    NO_DAYLIGHT = "no_daylight"
    LIGHTS_REFUSED = "lights_refused"      # more lights than a Frame takes, or one removed meanwhile


HoldStep = Annotated[int, Field(ge=-HOLD_STEPS_MAX, le=HOLD_STEPS_MAX)]


# ---- Bodies ----

class SetupOpen(Model):
    """POST …/setup/open: a tool's first ask."""
    tool: ToolId


class SetupAnswer(Model):
    """POST …/setup/answer: what was pressed, for the ask the console showed (`sequence`)."""
    sitting_id: UUID
    sequence: int = Field(ge=1)
    answer: Answer


class SetupHere(Model):
    """POST …/setup/here: the open page, each second."""
    sitting_id: UUID


class SetupStop(Model):
    """POST …/setup/stop. `left`: nobody pressed Stop, the page was left."""
    sitting_id: UUID
    left: bool = False


class SettingSaid(Model):
    """PUT …/setup/said: what the person says of one line of the TV's checklist, as they say it."""
    control: str = Field(min_length=1, max_length=64)
    said: LineSaid


class HoldChange(Model):
    """PUT …/setup/hold: steps from the picture as set up. Both 0 ends the hold."""
    brighter: HoldStep
    warmer: HoldStep


class LightChangesChange(Model):
    """PUT …/setup/light-changes: what a lamp that changes does to a card match at this Frame, from now on."""
    light_changes: LightChanges


# ---- Views ----

class SetupToolView(Model):
    """A tool on the list. `state`, `at`, `done`, `of`: facts.py `ToolStands`. `lacks`: it can't be used now,
    for want of the dark or of daylight."""
    tool: ToolId
    group: Group
    name: str
    about: str
    state: Standing
    at: float | None
    done: int | None
    of: int | None
    lacks: Needs | None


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


class ButtonView(Model):
    choice: str
    label: str


class ChecklistLineView(Model):
    """A setting of the TV as the TV calls it, and what was last said of it. `no_picture`: why no
    picture can show whether it is right; None: the one on the Frame now does."""
    control: str
    name: str
    path: str | None
    value: str
    why: str
    no_picture: str | None
    said: LineSaid | None


class SetupStepView(Model):
    """A step as the setup file words it, filled in. `hint`: why it is asked again. `right`, `wrong`: what
    the Frame should look like, and what it may look like instead."""
    step: StepId
    control: Control
    title: str
    hint: str | None
    say: tuple[str, ...]
    buttons: tuple[ButtonView, ...]
    checklist: tuple[ChecklistLineView, ...]
    right: Sketch | None
    wrong: tuple[Sketch, ...]


class SittingView(Model):
    """The tool in use and its one ask. `shown`: the Frame shows it and every light is as asked, so an
    answer means something. `waiting`: the lights that are not (`late`: long enough to say so)."""
    sitting_id: UUID
    sequence: int
    tool: ToolId
    step: SetupStepView
    place: tuple[int, int] | None       # this tool's place on the first evening, and how many it has
    can_restart: bool
    can_carry_on: bool                  # a light's change began this match again: it can go on where it was
    can_skip: bool
    light: RoomLightId | None
    low: bool
    narrowed: float                     # how far a pad has closed in, 0 to 1
    closeness: Closeness | None
    shown: bool
    waiting: tuple[WaitingLight, ...]
    late: bool
    unseen: bool                        # the Frame has not shown it yet, for longer than it takes


class HoldView(Model):
    brighter: int
    warmer: int
    until: float


class EndedView(Model):
    """How a tool ended (tools.py `ENDINGS`), what that means, and the tool it leads to when that is not simply
    the first evening's next and can be used now."""
    how: str
    words: str
    next: ToolId | None


ClosedBy = Literal["left", "silent", "display-gone"]


class ClosedView(Model):
    """The tool used last, when it closed with nobody's Stop: its page was left, its page said nothing for the length
    of a lease, or the display it was used on went away. `same_display`: that one is on the Frame now."""
    tool: ToolId
    why: ClosedBy
    at: float
    same_display: bool


class SetupView(Model):
    """A Frame's setup: every tool, and the one the first evening goes on with (`next`; None: it is done).
    `ended`: in the answer that ended a tool, how."""
    frame_id: str
    display_name: str | None            # None: no display is known on this Frame
    tools: tuple[SetupToolView, ...]
    first_evening: tuple[ToolId, ...]
    next: ToolId | None
    lights: tuple[SetupLightView, ...]
    room_off: bool                      # the lights together do not add up to the room as it was seen
    unproved: bool                      # the greys come from lamps alone and lamps together, never checked
    sitting: SittingView | None
    hold: HoldView | None
    light_changes: LightChanges         # what a lamp that changes does to a card match here
    ended: EndedView | None = None
    closed: ClosedView | None = None    # while no tool is open


def tools_view(house: House, file: SetupFile) -> tuple[SetupToolView, ...]:
    """The list, in the order the tools are declared: "Something changed" has no state of its own."""
    stands = standings(facts(house))
    out = []
    for tool, entry in TOOLS.items():
        words, stand = file.tools[tool], stands.get(tool)
        out.append(SetupToolView(tool=tool, group=entry.group, name=words.name, about=words.about,
                            state="to-do" if stand is None else stand.state, at=None if stand is None else stand.at,
                            done=None if stand is None else stand.done, of=None if stand is None else stand.of,
                            lacks=lacks(tool, house)))
    return tuple(out)


def _lights(house: House) -> tuple[SetupLightView, ...]:
    worked = facts(house).worked
    said = reach_said(house.matches)
    standing: Mapping[RoomLightId, object] = {} if worked is None else worked.standing
    out = []
    for light in house.lights.values():
        if light.fixed or light.measured:
            continue
        stands = None if worked is None or light.light not in standing else worked.standing[light.light]
        out.append(SetupLightView(light=light.light, name=light.name, on=light.on, asked=light.lamp,
                                  reaches=said[light.light][0] if light.light in said else None, matched_at=None if stands is None else stands.matched_at,
                                  closeness=None if stands is None else stands.closeness))
    return tuple(out)


_CAUSES: Final[dict[StepId, Cause]] = {
    StepId.BAND_FIX: "patches", StepId.LINES_FIX: "halos", StepId.CONTRAST_FIX: "whites", StepId.COLOUR_FIX: "colours",
    StepId.DARK_FIX: "blacks", StepId.HOLDS_FIX: "dimming"}


def _moved_words(moved: LampMoved, name: str) -> str:
    match moved.how:
        case "on" | "off":
            return f"{name} went {moved.how}"
        case "level":
            return f"{name} went from {round(moved.was * 100)} % to {round(moved.now * 100)} %"
        case "colour":
            return f"{name} changed color"


def _slots(sitting: Sitting, house: House, file: SetupFile) -> dict[str, str]:
    """What fills a step's slots now (tools.py `STEPS` says which step has which)."""
    light = None if sitting.light is None else house.lights.get(sitting.light)
    level = 0.0 if sitting.lamps is None or sitting.light is None else sitting.lamps.get(sitting.light, 0.0)
    left = [house.lights[one].name for one in sitting.queue if one in house.lights]
    return {
        "lamp": "This lamp" if light is None else light.name, "level": f"{round(level * 100)} %",
        "card": f"card {sitting.card}" if len(sitting.hung) > 1 else "the card",
        "left": ", ".join(left), "count": str(len(left)),
        "moved": ", ".join(_moved_words(one, house.lights[one.light].name) for one in sitting.moved if one.light in house.lights)
                 or "A lamp changed",
        "tool": file.tools[sitting.tool].name, "other": "" if sitting.other is None else file.tools[sitting.other].name}


def step_view(sitting: Sitting, house: House, file: SetupFile, display: str | None) -> SetupStepView:
    step = step_of(sitting)
    words, known = file.steps[step], STEPS[step]
    controls, slots = controls_of(file, display), _slots(sitting, house, file)

    def say(text: str) -> str:
        return filled(text, slots, controls)

    lines: tuple[ChecklistLineView, ...] = ()
    if known.control == "checklist":
        said = next((match.seen.lines for match in reversed(house.matches) if isinstance(match.seen, SettingsSeen)), {})
        said = {**said, **house.said}
        lines = tuple(ChecklistLineView(control=line.control, name=controls[line.control].name, path=controls[line.control].path,
                                        value=line.value, why=line.why, said=said.get(line.control), no_picture=line.no_picture)
                      for line in file.checklist if (not line.causes if step not in _CAUSES else _CAUSES[step] in line.causes))
    return SetupStepView(
        step=step, control=known.control, title=say(words.title),
        hint=say(words.hints[sitting.hint]) if sitting.hint in words.hints else None,
        say=tuple(say(line) for line in words.say),
        buttons=tuple(ButtonView(choice=choice, label=say(words.buttons[choice])) for choice in known.answers),
        checklist=lines, right=None if words.right is None else sketch(sitting, house.screen, words.right),
        wrong=tuple(sketch(sitting, house.screen, sample) for sample in words.wrong))


def sitting_view(sitting_id: UUID, sequence: int, sitting: Sitting, house: House, file: SetupFile, display: str | None, *,
                 shown: bool, late: bool, unseen: bool) -> SittingView:
    waiting = tuple(WaitingLight(light=light.light, name=light.name, by_hand=not light.lamp,
                                 level=(sitting.lamps or {}).get(light.light, 0.0))
                    for light in not_following(sitting, house))
    path = file.paths[FIRST_EVENING]
    return SittingView(
        sitting_id=sitting_id, sequence=sequence, tool=sitting.tool, step=step_view(sitting, house, file, display),
        place=(path.index(sitting.tool) + 1, len(path)) if sitting.tool in path else None,
        can_restart=can_restart(sitting), can_carry_on=sitting.before is not None, can_skip=can_skip(sitting), light=sitting.light, low=sitting.low,
        narrowed=0.0 if sitting.pad is None else sitting.pad.narrowed,
        closeness=sitting.closeness, shown=shown and not waiting, waiting=waiting, late=late, unseen=unseen)


def ended_view(tool: ToolId | None, how: str, house: House, file: SetupFile) -> EndedView:
    """`tool`: the one that ended; None: it was stopped."""
    words, path = file.endings[how], file.paths[FIRST_EVENING]
    if how == "done" and tool is not None:
        words = file.tools[tool].done or words
    if tool is not None and tool == path[-1] and first_due(path, facts(house)) is None:
        words = f"{words} {file.endings['first-evening']}"
    leads = ENDINGS[how]
    return EndedView(how=how, words=words, next=None if leads is None or lacks(leads, house) is not None else leads)


def no_display_view(frame_id: str) -> SetupView:
    """A Frame no display is known on: nothing to set up yet."""
    return SetupView(frame_id=frame_id, display_name=None, tools=(), first_evening=(), next=None, lights=(), room_off=False,
                     unproved=False, sitting=None, hold=None, light_changes="start-again")


def setup_view(frame_id: str, display_name: str | None, house: House, file: SetupFile, *, sitting: SittingView | None,
               hold: Hold | None, ended: EndedView | None = None, closed: ClosedView | None = None) -> SetupView:
    known = facts(house)
    worked, path = known.worked, file.paths[FIRST_EVENING]
    return SetupView(
        frame_id=frame_id, display_name=display_name, tools=tools_view(house, file), first_evening=path,
        next=first_due(path, known), lights=_lights(house),
        room_off=worked is not None and worked.room is not None and worked.room.failed,
        unproved=worked is not None and worked.state.unchecked, sitting=sitting,
        hold=None if hold is None or hold.until <= house.now else HoldView(
            brighter=hold.brighter, warmer=hold.warmer, until=hold.until), light_changes=house.light_changes, ended=ended, closed=closed)


__all__ = ["ButtonView", "ChecklistLineView", "ClosedBy", "ClosedView", "EndedView", "HoldChange", "HoldView", "LightChangesChange", "SettingSaid", "SetupAnswer", "SetupHere", "SetupLightView",
           "SetupOpen", "SetupRefusal", "SetupStop", "SetupView", "SittingView", "SetupStepView", "SetupToolView", "WaitingLight", "ended_view", "no_display_view",
           "setup_view", "sitting_view", "step_view", "tools_view"]
