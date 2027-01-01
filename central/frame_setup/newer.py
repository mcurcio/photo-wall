"""A newer setup file over the one Central ships (decision 0066 §6). Pure.

`document_of` reads what the repository holds; `used` makes the file in use. Each entry of the newer file
stands or falls by itself: one this version of Central does not know, or that fails a check, leaves the
built-in entry in place and the rest is used. What it makes always passes every check the built-in one does.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, TypeVar

from pydantic import TypeAdapter, ValidationError

from central.frame_setup.setup_file import (
    Checklist,
    FileNumber,
    SetupFile,
    StepWords,
    ToolWords,
    Tvs,
    Words,
    checklist_problem,
    common_controls,
    file_problems,
    path_problem,
    step_problem,
    tool_problem,
    tvs_problem,
    words_problem,
)
from central.frame_setup.tools import ENDINGS, StepId, ToolId

Document = Mapping[str, Any]
T = TypeVar("T")
MAX_FILE_BYTES: Final = 256 * 1024


class NotASetupFile(ValueError):
    """What was read is no setup file at all: not JSON, or without its number or its news."""


@dataclass(frozen=True)
class Used:
    """`passed_over`: each entry of the newer file that is not used, and why."""
    file: SetupFile
    passed_over: Mapping[str, str]


def document_of(body: bytes) -> dict[str, Any]:
    """`body` as a document the database can keep. NotASetupFile."""
    def refused(constant: str) -> None:
        raise ValueError(constant)
    try:
        document = json.loads(body, parse_constant=refused)
        kept = json.dumps(document, ensure_ascii=False, allow_nan=False).encode()     # nor is half a surrogate pair, or 1e400
    except (ValueError, RecursionError) as error:
        raise NotASetupFile("it is not JSON") from error
    if "\\u0000" in kept.decode() or not isinstance(document, dict):
        raise NotASetupFile("it is not a document")
    for key in ("number", "news"):
        try:
            _HEAD[key].validate_python(document.get(key), strict=True)
        except ValidationError as error:
            raise NotASetupFile(f"it has no {key}") from error
    if (why := words_problem(document["news"])) is not None:
        raise NotASetupFile(f"its news: {why}")
    return document


def used(built_in: SetupFile, document: Document) -> Used:
    """`built_in` with every entry of `document` this version can use; `built_in` itself when `document` is
    not newer (a higher number wins, so an old file never covers newer words)."""
    if document["number"] <= built_in.number:
        return Used(built_in, {})
    passed = {key: "not in this version" for key in document if key not in SetupFile.model_fields}

    def whole(key: str, as_: TypeAdapter[T], mine: T, problem: Callable[[T], str | None]) -> T:
        """A list read as one entry."""
        if key not in document:
            return mine
        value, why = _read(as_, document[key], problem)
        if value is None:
            passed[key] = why
            return mine
        return value

    def each(key: str, as_: TypeAdapter[T], mine: Mapping[Any, T], problem: Callable[[Any, T], str | None],
             known: Callable[[str], Any] = str) -> dict[Any, T]:
        """A section of entries by id, each read by itself."""
        out, given = dict(mine), document.get(key, {})
        if not isinstance(given, dict):
            passed[key] = "it is not a section"
            return out
        for name, entry in given.items():
            try:
                found = known(name)
            except ValueError:
                passed[f"{key} {name}"] = "not in this version"
                continue
            value, why = _read(as_, entry, lambda one, found=found: problem(found, one))
            if value is None:
                passed[f"{key} {name}"] = why
            else:
                out[found] = value
        return out

    tvs = whole("tvs", _TVS, built_in.tvs, lambda given: (
        tvs_problem(given) or (
            None if common_controls(built_in.tvs) <= common_controls(given) else "it lacks a name this version uses")))
    controls = common_controls(tvs)
    file = SetupFile(
        number=document["number"], news=document["news"], tvs=tvs,
        checklist=whole("checklist", _CHECKLIST, built_in.checklist, lambda lines: checklist_problem(lines, controls)),
        tools=each("tools", _TOOL, built_in.tools, lambda _, words: tool_problem(words), ToolId),
        steps=each("steps", _STEP, built_in.steps, lambda step, words: step_problem(step, words, controls), StepId),
        endings=each("endings", _WORDS, built_in.endings, lambda _, words: words_problem(words), _ending),
        paths=each("paths", _PATH, built_in.paths, lambda _, path: path_problem(path)))
    problems = file_problems(file)
    return Used(built_in, {**passed, **problems}) if problems else Used(file, passed)


def says_the_same(one: SetupFile, other: SetupFile) -> bool:
    """Nothing a person would see differs."""
    return one.model_copy(update={"number": other.number, "news": other.news}) == other


def _ending(name: str) -> str:
    if name not in ENDINGS:
        raise ValueError(name)
    return name


def _read(as_: TypeAdapter[T], entry: object, problem: Callable[[T], str | None]) -> tuple[T | None, str]:
    """The entry, or None and why it can't be used. Read as JSON, as the built-in file is."""
    try:
        value = as_.validate_json(json.dumps(entry))
    except ValidationError as error:
        return None, f"not understood: {error.errors()[0]['msg']}"
    why = problem(value)
    return (value, "") if why is None else (None, why)


_HEAD: Final[dict[str, TypeAdapter[Any]]] = {"number": TypeAdapter(FileNumber), "news": TypeAdapter(Words)}
_TVS: Final = TypeAdapter(Tvs)
_CHECKLIST: Final = TypeAdapter(Checklist)
_TOOL: Final = TypeAdapter(ToolWords)
_STEP: Final = TypeAdapter(StepWords)
_WORDS: Final[TypeAdapter[str]] = TypeAdapter(Words)
_PATH: Final = TypeAdapter(tuple[ToolId, ...])


__all__ = ["MAX_FILE_BYTES", "Document", "NotASetupFile", "Used", "document_of", "says_the_same", "used"]
