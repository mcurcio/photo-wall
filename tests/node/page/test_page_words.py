"""The Pi's page says what the console says (decision 0055): each word table of appliance/page/words.py is
held to the console's *-words.ts, whose source a Pi's package cannot carry, and its colours to tokens.css.

Mutation probes: change one letter of any table, drop a row, or change one colour: each fails here."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Final

import pytest
from support.repo import REPO

from appliance.page import html, words
from contracts.layers import CANT_TELL, PlayerReason, PortReason, StartStepName

SRC: Final = REPO / "central/console/src"
_STRING: Final = r'"(?:[^"\\]|\\.)*"'
# What the console says by a link beside the line, or of its Details, which this page has not.
_ONLY_THERE: Final = (" Details names it.",)


def source(name: str) -> str:
    return (SRC / "domain" / f"{name}-words.ts").read_text()


def table(module: str, const: str) -> dict[str, str]:
    """`const NAME: ... = { key: "words", key: { why: "words" }, ... };` of a words module, as code -> words."""
    body = re.search(rf"const {const}\b[^=]*= \{{\n(.*?)^\}};", source(module), re.DOTALL | re.MULTILINE)
    assert body is not None, (module, const)
    rows = re.findall(rf"^  (\w+): (?:\{{ why: )?({_STRING}|CANT_TELL|SEE_PLAYER)", body[1], re.MULTILINE)
    named = {"CANT_TELL": words.CANT_TELL_WORD, "SEE_PLAYER": words.SEE_PLAYER}
    return {key: named.get(value) or json.loads(value) for key, value in rows}


def ours(given: Mapping[StrEnum, str]) -> dict[str, str]:
    return {key.value: said for key, said in given.items()}


@pytest.mark.parametrize(("module", "const", "here"), [
    ("node", "NODE_FAULTS", words.NODE_FAULTS), ("node", "START_STEPS", words.START_STEPS),
    ("player", "PLAYER_STATES", words.PLAYER_STATES), ("player", "PLAYER_NOTES", words.PLAYER_NOTES),
    ("player", "STOPPED_SAYS", words.PLAYER_STOPPED_SAYS), ("player", "NOTE_SAYS", words.PLAYER_NOTE_SAYS),
    ("port", "PORT_WORDS", words.PORT_STATES), ("port", "PLAYER_REASONS", words.PLAYER_REASONS),
    ("display", "DISPLAY_WORDS", words.DISPLAY_STATES)])
def test_each_table_is_the_consoles_word_for_word(module, const, here):
    assert ours(here) == table(module, const)


def test_a_nodes_faults_say_what_the_consoles_say_but_for_its_details():
    there = {key: said for key, said in table("node", "FAULT_SAYS").items()}
    for only in _ONLY_THERE:
        there = {key: said.replace(only, "") for key, said in there.items()}
    assert ours(words.NODE_FAULT_SAYS) == there


def test_a_ports_own_reasons_are_the_consoles_and_its_untold_frame():
    there = table("port", "PORT_REASONS")
    untold = re.search(rf"const UNTOLD: Reason = \{{ why: ({_STRING})", source("port"))
    assert untold is not None
    assert ours(words.PORT_REASONS) == {**there, PortReason.NO_FRAME_PLACED.value: json.loads(untold[1])}


@pytest.mark.parametrize(("module", "sentences"), [
    ("node", (words.HEALTHY, words.STARTING, words.NODE_SILENT)),
    ("player", (words.PLAYER_STARTING_SAYS, words.PLAYER_NOT_RESPONDING_SAYS, words.PLAYER_STOPPED_UNSAID,
                words.PLAYER_UNKNOWN)),
    ("port", (words.CHECK_CABLE, words.DROPS_WHEN_OFF, words.NO_FRAME, words.PORT_UNKNOWN, words.SEE_PLAYER)),
    ("display", (words.DISPLAY_NOT_ASKED, words.DISPLAY_CANNOT_SAY, words.DISPLAY_WANTED_ON, words.DISPLAY_OTHER_INPUT))])
def test_each_sentence_stands_in_the_consoles_source(module, sentences):
    assert [said for said in sentences if json.dumps(said) not in source(module)] == []


def test_a_word_with_no_reason_is_worded_and_every_reason_has_one():
    assert set(words.PLAYER_REASONS) == set(PlayerReason) and set(words.PORT_REASONS) == set(PortReason)
    assert set(words.START_STEPS) == set(StartStepName) - {StartStepName.DONE}
    assert f"{words.NO_REASON}`" in source("port") and words.CANT_TELL_WORD in (SRC / "domain/layer-words.ts").read_text()
    assert CANT_TELL == "cant_tell"


@pytest.mark.parametrize(("scheme", "block"), [
    (html.DARK, 0), (html.LIGHT, 1)])
def test_the_colours_are_the_consoles_tokens(scheme, block):
    css = (SRC / "design/tokens.css").read_text()
    found = {name: re.findall(rf"--(?:pw-|color-)?{name}: *(#[0-9a-f]{{3,6}})\b", css) for name in scheme}
    assert {name: values[block] for name, values in found.items()} == dict(scheme), found


@pytest.mark.parametrize(("output", "name"), [("HDMI-A-1", "HDMI 1"), ("HDMI-A-2", "HDMI 2"), ("DSI-1", "DSI-1")])
def test_a_port_is_named_as_the_console_names_it(output, name):
    assert words.port_name(output) == name


def test_on_and_off_are_worded_as_on_the_console():
    power = json.loads((SRC / "powerWords.json").read_text())["power"]
    assert (words.ALL_OFF, words.ALL_ON, words.RESUME, words.YOU_RESUME) == (
        power["allOff"], power["allOn"], power["resume"], power["youResume"])
    assert words.HELD_UNTIL + "{until}" == power["held"]
