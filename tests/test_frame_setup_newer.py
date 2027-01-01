"""A newer setup file over the built-in one (central/frame_setup/newer.py), what the look does with what it
reads (sync.py), and the check a pull request's file passes (scripts/check_setup_file.py)."""
from __future__ import annotations

import asyncio
import copy
import json
from contextlib import nullcontext

import pytest
from test_frame_setup_flow import family_room

from central.frame_setup.facts import facts, first_due, standings
from central.frame_setup.newer import (
    NotASetupFile,
    document_of,
    says_the_same,
    used,
)
from central.frame_setup.setup_file import built_in, file_problems, path_problem
from central.frame_setup.sync import SETUP_FILE, SyncSetupFileHandler
from central.frame_setup.tools import FIRST_EVENING, TOOLS, StepId, ToolId
from central.kernel.handling import OriginUnavailable
from central.kernel.job_types import SyncSetupFile
from central.kernel.ports import RepositoryFile
from contracts.time import ManualClock
from scripts.check_setup_file import ROOT, main, problems

TEXT = (ROOT / SETUP_FILE).read_text()


def newer(change=lambda document: None) -> dict:
    document = {**json.loads(TEXT), "number": built_in().number + 1, "news": "Better words."}
    change(document)
    return document_of(json.dumps(document).encode())


def test_new_words_are_used_and_the_rest_stays():
    def change(document):
        document["steps"] = {"band": {**document["steps"]["band"], "title": "Is the wide band even?"}}
        del document["tools"], document["tvs"], document["checklist"]
    got = used(built_in(), newer(change))
    assert got.passed_over == {} and got.file.number == built_in().number + 1 and got.file.news == "Better words."
    assert got.file.steps[StepId.BAND].title == "Is the wide band even?"
    assert got.file.steps[StepId.BLACK] == built_in().steps[StepId.BLACK] and got.file.tvs == built_in().tvs


@pytest.mark.parametrize("number", [1, built_in().number])
def test_a_file_that_is_not_newer_never_covers_the_built_in_one(number):
    got = used(built_in(), newer(lambda document: document.update(number=number, endings={"done": "Old."})))
    assert got.file is built_in() and not got.passed_over


BREAKS = {
    "steps band": lambda d: d["steps"]["band"]["buttons"].pop("cant-tell"),
    "steps black": lambda d: d["steps"]["black"].update(say=["Press {nose}."]),
    "steps greys": lambda d: d["steps"]["greys"].pop("right"),
    "steps sun-dial": lambda d: d["steps"].update({"sun-dial": {"title": "Sun"}}),
    "steps holds": lambda d: d["steps"]["holds"].update(movie="a field of a later version"),
    "tools black": lambda d: d["tools"].update(black=7),
    "tools periscope": lambda d: d["tools"].update(periscope={"name": "P", "about": "Q"}),
    "endings done": lambda d: d["endings"].update(done="{lamp} is done."),
    "endings exploded": lambda d: d["endings"].update(exploded="Oh."),
    "paths first-evening": lambda d: d["paths"].update({"first-evening": ["greys", "tv-settings"]}),
    "paths later": lambda d: d["paths"].update(later=["tv-settings", "changed"]),
    "tools seat": lambda d: d["tools"]["seat"].update(about="Lower {tv.brightness}."),
    "movies": lambda d: d.update(movies={"a": 1}),
    "checklist": lambda d: d["checklist"].append({"control": "nose", "value": "Off", "why": "Why not."}),
    "tvs": lambda d: d["tvs"].clear(),
    "steps": lambda d: d.update(steps=[]),
}


def test_a_checklist_with_no_line_for_a_fault_is_passed_over():
    def change(document):
        for line in document["checklist"]:
            line.pop("causes", None)
    got = used(built_in(), newer(change))
    assert list(got.passed_over) == ["checklist"] and got.file.checklist == built_in().checklist


@pytest.mark.parametrize("tool", ToolId)
def test_every_path_that_is_accepted_can_be_followed(tool):
    path = (ToolId.TV_SETTINGS, tool) if tool is not ToolId.TV_SETTINGS else (tool,)
    settled = tool in standings(facts(family_room().house()))
    assert (path_problem(path) is None) == settled == TOOLS[tool].settles
    if settled:
        assert first_due(path, facts(family_room().house())) is ToolId.TV_SETTINGS


@pytest.mark.parametrize("entry", BREAKS)
def test_an_entry_that_cant_be_used_is_passed_over_alone(entry):
    def change(document):
        document["endings"]["stopped"] = "Stopped here."
        BREAKS[entry](document)
    got = used(built_in(), newer(change))
    assert list(got.passed_over) == [entry]
    assert got.file.endings["stopped"] == "Stopped here.", "the rest is used"
    assert file_problems(got.file) == {}
    untouched = got.file.model_copy(update={"endings": built_in().endings})
    assert says_the_same(untouched, built_in()), "the built-in entry stands"


def test_tv_names_that_drop_a_name_words_still_use_are_passed_over():
    def change(document):
        document["tvs"][-1]["controls"].pop("sharpness")
    got = used(built_in(), newer(change))
    assert list(got.passed_over) == ["tvs"] and got.file.tvs == built_in().tvs


def test_a_new_control_comes_with_the_line_and_the_words_that_use_it():
    def change(document):
        document["tvs"][-1]["controls"]["glow"] = {"name": "Glow"}
        document["checklist"].append({"control": "glow", "value": "Off", "why": "It adds light."})
        document["steps"]["tv-photo"]["say"].append("Is {tv.glow} off?")
    got = used(built_in(), newer(change))
    assert got.passed_over == {} and got.file.checklist[-1].control == "glow"


def test_a_shorter_first_evening_is_used():
    got = used(built_in(), newer(lambda d: d["paths"].update({FIRST_EVENING: ["tv-settings", "brightness"]})))
    assert got.file.paths[FIRST_EVENING] == (ToolId.TV_SETTINGS, ToolId.BRIGHTNESS)


def test_a_number_and_its_news_alone_change_nothing_a_person_sees():
    assert says_the_same(used(built_in(), newer()).file, built_in())


@pytest.mark.parametrize("body", [
    b"", b"<html>", b"[]", b'{"number": 3}', b'{"number": "3", "news": "x"}', b'{"number": true, "news": "x"}',
    b'{"number": 0, "news": "x"}', b'{"number": 3, "news": ""}', b'{"number": 3, "news": "x", "y": NaN}', b'{"number": 3, "news": "x", "y": 1e400}', b'{"number": 3, "news": "See {tool}."}',
    b'{"number": 3, "news": "x", "y": "\\u0000"}', b'{"number": 3, "news": "x", "y": "\\ud800"}', b"\xff\xfe", b"[" * 100_000])
def test_what_is_no_setup_file_is_refused(body):
    with pytest.raises(NotASetupFile):
        document_of(body)


class House:
    """The repository, and what was found in it."""

    def __init__(self, read) -> None:
        self.read, self.kept, self.asked = read, [], None

    def begin(self):
        return nullcontext(None)

    async def read_file(self, path, *, etag, max_bytes):
        self.asked = (path, etag)
        if isinstance(self.read, Exception):
            raise self.read
        return self.read

    def etag_within(self, tx):
        return '"before"'

    def found_within(self, tx, document, *, etag, now):
        self.kept.append((document["number"], etag, now))

    def look(self):
        asyncio.run(SyncSetupFileHandler(files=self, found=self, transactions=self, clock=ManualClock(50.0)).handle(SyncSetupFile()))


def test_the_look_keeps_what_it_read_and_asks_with_the_etag_it_had():
    house = House(RepositoryFile(TEXT.encode(), '"now"'))
    house.look()
    assert house.asked == (SETUP_FILE, '"before"') and house.kept == [(built_in().number, '"now"', 50.0)]


@pytest.mark.parametrize("read", [None, RepositoryFile(b"<html>", '"x"')])
def test_an_unchanged_or_unreadable_file_leaves_what_was_found(read):
    house = House(read)
    house.look()
    assert house.kept == []


def test_an_origin_that_does_not_answer_fails_the_look():
    with pytest.raises(OriginUnavailable):
        House(OriginUnavailable("origin_unreachable")).look()


def _text(**over) -> str:
    return json.dumps({**copy.deepcopy(json.loads(TEXT)), **over})


def test_the_pull_request_check():
    number = built_in().number
    assert main([]) == 0 and problems(TEXT, TEXT) == [] and problems(TEXT, None) == []
    assert problems(_text(news="Other."), TEXT) == [f"number: it changed, so its number goes up from {number}"]
    assert problems(_text(number=number + 1), TEXT) == ["news: it changed, so say what is new"]
    assert problems(_text(number=number + 1, news="Other."), TEXT) == []
    assert problems(_text(endings={}), None)
