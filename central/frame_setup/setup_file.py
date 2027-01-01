"""The setup file (decision 0066): what every step of a Frame's setup says, what each TV calls its controls,
the TV's checklist, the sample pictures and the paths, as data. What each answer leads to is flow.py's.

`built_in()` is the file Central ships (setup.json); newer.py takes a newer one over it. `step_problem` and `path_problem` are the checks each
entry passes by itself, so that one bad entry never costs the others. Pure but for reading that one file.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import Field

from central.frame_setup.tools import ENDINGS, FIRST_EVENING, STEPS, TOOLS, StepId, ToolId
from contracts.models import Model

Words = Annotated[str, Field(min_length=1, max_length=400)]
Label = Annotated[str, Field(min_length=1, max_length=60)]
ControlId = Annotated[str, Field(pattern=r"^[a-z][a-z-]{0,39}$")]
Cause = Literal["patches", "dimming"]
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
    """One setting of the TV: the control, what it should say, and why. `causes`: what the picture shows
    when it is wrong, for the second look at that fault."""
    control: ControlId
    value: Label
    why: Words
    causes: tuple[Cause, ...] = ()


class Control(Model):
    """What a TV calls a control, and where its menus hold it."""
    name: Label
    path: Label | None = None


class TvNames(Model):
    """`maker`: found in the display's name; None: any TV, and the last entry."""
    maker: str | None = None
    controls: dict[ControlId, Control]


FileNumber = Annotated[int, Field(ge=1, le=2_000_000_000)]
Checklist = Annotated[tuple[ChecklistLine, ...], Field(min_length=1, max_length=32)]
Tvs = Annotated[tuple[TvNames, ...], Field(min_length=1)]


class SetupFile(Model):
    """`number` goes up with every change; `news` says what changed, to the person offered it. `endings`: what each way a tool can end means (tools.py `ENDINGS`)."""
    number: FileNumber
    news: Words
    tools: dict[ToolId, ToolWords]
    steps: dict[StepId, StepWords]
    endings: dict[str, Words]
    checklist: Checklist
    tvs: Tvs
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


__all__ = ["Cause", "Checklist", "ChecklistLine", "Control", "FileNumber", "Sample", "SetupFile", "StepWords", "ToolWords", "TvNames", "Tvs", "Words", "built_in",
           "common_controls", "controls_of", "file_problems", "filled", "path_problem", "step_problem"]
