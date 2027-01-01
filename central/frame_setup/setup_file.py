"""The setup file (decision 0066): what every step of a Frame's setup says, what each TV calls its controls,
the TV's checklist, the sample pictures and the paths, as data. What each answer leads to is flow.py's.

`built_in()` is the file Central ships (setup.json). `step_problem` and `path_problem` are the checks each
entry passes by itself, so that one bad entry never costs the others. Pure but for reading that one file.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal, get_args

from pydantic import Field

from central.frame_setup.tools import ENDINGS, FIRST_EVENING, STEPS, TOOLS, StepId, ToolId
from contracts.models import Model

Words = Annotated[str, Field(min_length=1, max_length=400)]
Label = Annotated[str, Field(min_length=1, max_length=60)]
ControlId = Annotated[str, Field(pattern=r"^[a-z][a-z-]{0,39}$")]
Cause = Literal["patches", "halos", "whites", "colours", "blacks", "dimming"]
CAUSE_TOOL: Final[dict[Cause, ToolId]] = {
    "patches": ToolId.GREY_BAND, "halos": ToolId.GREY_BAND, "whites": ToolId.WHITES, "colours": ToolId.WHITES,
    "blacks": ToolId.BRIGHTNESS, "dimming": ToolId.HOLDS}
SLOT: Final = re.compile(r"\{([^{}]*)\}")
TV: Final = "tv."


class Sample(Model):
    """A picture on the phone of what the Frame may look like: the step's test picture with some of its
    parts darker or lighter (`shade`, by part, -1 to 1), larger than life. None shaded: as it should be."""
    caption: Label
    shade: dict[Annotated[int, Field(ge=0, le=31)], Annotated[float, Field(ge=-1, le=1)]] = {}


class StepWords(Model):
    """A step: its words, one label for each of its answers, a line for each hint it may be put again with,
    and its samples. Words may hold the step's slots, `{lamp}`, and the TV's controls, `{tv.brightness}`."""
    title: Label
    say: Annotated[tuple[Words, ...], Field(max_length=6)]
    buttons: dict[str, Label]
    hints: dict[str, Words] = {}
    right: Sample | None = None
    wrong: Annotated[tuple[Sample, ...], Field(max_length=2)] = ()


class ToolWords(Model):
    """`done`: said when it ended as it should; None: the file's own word for that (`endings`)."""
    name: Label
    about: Words
    done: Words | None = None


class ChecklistLine(Model):
    """One setting of the TV: the control, what it should say, and why. Exactly one of `causes`, what a picture on
    the Frame shows when it is wrong, and `no_picture`, why none can. The first kind is turned in the tool that has
    that picture up (`CAUSE_TOOL`), the second in the TV's list: so none is set with another's picture up."""
    control: ControlId
    value: Label
    why: Words
    causes: tuple[Cause, ...] = ()
    no_picture: Words | None = None


class Control(Model):
    """What a TV calls a control, and where its menus hold it."""
    name: Label
    path: Label | None = None


class TvNames(Model):
    """`maker`: found in the display's name; None: any TV, and the last entry."""
    maker: str | None = None
    controls: dict[ControlId, Control]


class SetupFile(Model):
    """`number` goes up with every change. `endings`: what each way a tool can end means (tools.py `ENDINGS`)."""
    number: int = Field(ge=1)
    tools: dict[ToolId, ToolWords]
    steps: dict[StepId, StepWords]
    endings: dict[str, Words]
    checklist: Annotated[tuple[ChecklistLine, ...], Field(min_length=1, max_length=32)]
    tvs: Annotated[tuple[TvNames, ...], Field(min_length=1)]
    paths: dict[str, tuple[ToolId, ...]]


# ---- The checks ----

def step_problem(step: StepId, words: StepWords, controls: Iterable[str]) -> str | None:
    """Why `words` can't be used for `step`; None: they can. `controls`: those every TV has a name for."""
    known = STEPS[step]
    if set(words.buttons) != set(known.answers):
        return f"its buttons are not {sorted(known.answers)}"
    if set(words.hints) != set(known.hints):
        return f"its hints are not {sorted(known.hints)}"
    allowed = known.slots | ({TV + control for control in controls} if known.tv else set())
    texts = (words.title, *words.say, *words.buttons.values(), *words.hints.values())
    unknown = {slot for text in texts for slot in SLOT.findall(text)} - allowed
    if unknown:
        return f"nothing fills {sorted(unknown)}"
    samples = (*(() if words.right is None else (words.right,)), *words.wrong)
    if known.parts is None:
        return "a sample of a step that shows no test picture" if samples else None
    if words.right is None:
        return "no sample of what is right"
    if any(part >= known.parts for sample in samples for part in sample.shade):
        return "a sample shades a part that is not there"
    return None


def path_problem(path: tuple[ToolId, ...]) -> str | None:
    """Why `path` can't be walked: the TV comes before anything Photo Wall corrects, and once each."""
    groups = [TOOLS[tool].group for tool in path]
    if not path or len(set(path)) != len(path):
        return "it is empty, or has a tool twice"
    if "photo-wall" in groups and (ToolId.TV_SETTINGS not in path or "tv" in groups[groups.index("photo-wall"):]):
        return "the TV does not come first"
    return None


def line_problem(line: ChecklistLine) -> str | None:
    """Why a setting of the TV can't be used: each is set against a picture the Frame draws, or says why not."""
    if bool(line.causes) == (line.no_picture is not None):
        return "it says both what a picture shows and that none can" if line.causes else "it names no picture that judges it, nor why none can"
    return "its faults show in two tools" if len({CAUSE_TOOL[cause] for cause in line.causes}) > 1 else None


def file_problems(file: SetupFile) -> dict[str, str]:
    """Every entry of a whole file that fails its check, or is missing."""
    controls = common_controls(file.tvs)
    out = {f"step {step}": why for step, words in file.steps.items()
           if (why := step_problem(step, words, controls)) is not None}
    out |= {f"path {name}": why for name, path in file.paths.items() if (why := path_problem(path)) is not None}
    out |= {f"step {step}": "missing" for step in StepId if step not in file.steps}
    out |= {f"tool {tool}": "missing" for tool in ToolId if tool not in file.tools}
    out |= {f"ending {ending}": "missing" for ending in ENDINGS if ending not in file.endings}
    out |= {f"ending {ending}": "nothing fills a slot here" for ending, words in file.endings.items() if SLOT.search(words)}
    out |= {f"ending {ending}": "no tool ends so" for ending in file.endings if ending not in ENDINGS}
    out |= {f"checklist {line.control}": "a TV has no name for it" for line in file.checklist if line.control not in controls}
    out |= {f"checklist {line.control}": why for line in file.checklist if (why := line_problem(line)) is not None}
    out |= {f"cause {cause}": "no setting is behind it" for cause in get_args(Cause)
            if not any(cause in line.causes for line in file.checklist)}
    if FIRST_EVENING not in file.paths:
        out[f"path {FIRST_EVENING}"] = "missing"
    if file.tvs[-1].maker is not None:
        out["tvs"] = "the last one must fit any TV"
    return out


def common_controls(tvs: tuple[TvNames, ...]) -> frozenset[str]:
    """The controls the entry for any TV names: another TV's entry names those it calls otherwise."""
    return frozenset(tvs[-1].controls)


@cache
def built_in() -> SetupFile:
    """The file this version of Central ships."""
    return SetupFile.model_validate_json(Path(__file__).with_name("setup.json").read_bytes())


# ---- Filled in ----

def controls_of(file: SetupFile, display: str | None) -> Mapping[str, Control]:
    """What this display calls its controls: its maker's names over those for any TV."""
    named = next((tv.controls for tv in file.tvs if tv.maker and display and tv.maker.lower() in display.lower()), {})
    return {**file.tvs[-1].controls, **named}


def filled(text: str, slots: Mapping[str, str], controls: Mapping[str, Control]) -> str:
    """`text` with its slots filled; a slot nothing fills is left out."""
    def value(found: re.Match[str]) -> str:
        slot = found.group(1)
        if slot.startswith(TV):
            control = controls.get(slot.removeprefix(TV))
            return "" if control is None else control.name
        return slots.get(slot, "")
    return SLOT.sub(value, text)


__all__ = ["CAUSE_TOOL", "Cause", "ChecklistLine", "Control", "Sample", "SetupFile", "StepWords", "ToolWords", "TvNames", "built_in",
           "common_controls", "controls_of", "file_problems", "filled", "line_problem", "path_problem", "step_problem"]
