"""Each layer in the console's words (decision 0038, steps 3 to 6): domain/node-words.ts,
player-words.ts, port-words.ts, display-words.ts, central-words.ts and needs-you.ts, run under Node as
tests/test_console_reboot.py runs domain/reboot.ts. Each word is an exhaustive `Record` over the
generated contract, so a code Central adds fails the typecheck; what is held here is what each section
says of a state, that a bad word's colour is Central's `needs_you` alone, and that no explanation is
said twice or shown as a token. Without Node it skips on a developer machine, but FAILS where the
checks are meant to run in full.

Mutation probes: colour a bad word without `needs_you`; count the entries instead of reading the
count; drop the Display's "when last asked"; make `centralSays` ignore /healthz: each fails here.
"""
import inspect
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from test_console_flow import _require_node

from appliance.boot import node_bootstrap
from appliance.kernel.node_start import UNIT_FAILED

SRC = Path(__file__).parents[1] / "central/console/src"
NOW = 1_791_902_400  # 2026-10-13 14:40 UTC, shown in UTC below
HREF = {"centralHref": "#/hardware", "wallHref": "#/wall"}

SCRIPT = r"""
const base = process.argv[1];
const load = (name) => import(new URL(`${name}-words.ts`, base).href);
const modules = { node: await load("node"), player: await load("player"), port: await load("port"),
  display: await load("display"), central: await load("central"), needs: await import(new URL("needs-you.ts", base).href) };
const asks = JSON.parse(process.argv[2]);
console.log(JSON.stringify(asks.map(([module, name, ...given]) => {
  const value = modules[module][name];
  return (typeof value === "function" ? value(...given) : value) ?? null;
})));
"""


def ask(*asks):
    """Each (module, name, *arguments) answered by the module itself."""
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "domain/x").as_uri(), json.dumps(asks)],
        capture_output=True, text=True, timeout=30, check=False, env={**os.environ, "TZ": "UTC"})
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def node(**change):
    return {"reach": "online", "version": "v1", "boot": "b", "kind": None, "start": {"step": "done", "failed": None},
            "wrong": [], "since": None, "last_heard": None, **change}


SILENT = {"version": None, "boot": None, "start": None, "wrong": "cant_tell"}


def player(**change):
    return {"state": "running", "why_stopped": None, "notes": [], "version": "1.0", "since": None, **change}


def display(**change):
    return {"state": "on", "since": NOW - 60, "last_answered": "2026-10-13T07:00:00Z", "last_power_change": "confirmed",
            "drops_signal_when_off": False, "identity": None, **change}


def port(**change):
    return {"output_id": "HDMI-A-1", "state": "connected", "since": None, "picture_size": [2560, 1440], "meant_off": False,
            "no_picture": None, "display": display(), **change}


KITCHEN = {"id": "kitchen", "name": "Kitchen", "href": "#/k", "powerHref": "#/k/power"}


def need(layer, word, severity="alarm"):
    return {"layer": layer, "word": word, "severity": severity,
            **({"output_id": "HDMI-A-1"} if layer in ("port", "display") else {})}


def said(words):
    """A section as it reads: its chips, its receipt and its sentences with their links' words."""
    return ([(chip["severity"], chip["label"]) for chip in words["chips"]], words.get("receipt"),
            [" ".join([say["text"], *(link["text"] for link in say.get("links") or ())]) for say in words["says"]])


def node_says(stated, *needs):
    [words] = ask(("node", "nodeSays", {"node": stated}, {"needs": needs, "now": NOW, **HREF}))
    return said(words)


def player_says(stated, *needs, on=None):
    [words] = ask(("player", "playerSays", {"node": on or node(), "player": stated}, {"needs": needs, "now": NOW}))
    return said(words)


def port_says(stated, *needs, feeds=KITCHEN, on=None):
    [words] = ask(("port", "portSays", stated, {"needs": needs, "feeds": feeds, "node": on or node(), **HREF}))
    return said(words)


def display_says(stated, *needs, feeds=KITCHEN, **on):
    [words] = ask(("display", "displaySays", port(display=stated, **on), {"needs": needs, "feeds": feeds}))
    return said(words)


def failed(reason="player_preparer.no_room", step="prepare_player", needed=None, room=None):
    return node(wrong=["start_failed"], start={"step": step, "failed": {"reason": reason, "needed_bytes": needed, "room_bytes": room}})


def test_a_node_says_how_it_is_or_why_nobody_can_tell():
    assert node_says(node()) == ([("ok", "Online"), ("ok", "Healthy")], None, [])
    assert node_says(node(start={"step": "storage", "failed": None})) == (
        [("ok", "Online"), ("notice", "Starting")], None, ["Preparing its storage."])
    # Not reached: how it is stays unsaid, whatever it last said.
    assert node_says(node(reach="offline", last_heard=NOW - 3600, wrong=["too_hot"]), need("node", "offline")) == (
        [("alarm", "Offline")], "last heard 13:40 UTC",
        ["Check that it has power and that its network is up. It comes back here by itself."])
    assert node_says(node(reach="cant_tell")) == (
        [("unknown", "Can't tell")], None, ["Central cannot tell whether it reaches this Node. See Central"])
    # On a release from before it spoke for itself: one sentence, nothing counted.
    chips, _, [older] = node_says(node(**SILENT))
    assert chips == [("ok", "Online"), ("unknown", "Can't tell")] and older.startswith("It runs an older release")
    assert node_says(node(wrong="cant_tell"))[2] == ["The part of the Node that says how it is has stopped."]


def test_a_bad_words_colour_is_centrals_needs_you_and_grey_without_it():
    hot = node(wrong=["too_hot"])
    assert node_says(hot)[0][1] == ("unknown", "Too hot")
    assert node_says(hot, need("node", "too_hot", "notice"))[0][1] == ("notice", "Too hot")
    assert node_says(node(reach="offline", last_heard=None)) == ([("unknown", "Offline")], None, [])
    stopped = player(state="stopped", why_stopped="ended")
    assert player_says(stopped)[0] == [("unknown", "Stopped")]
    assert player_says(stopped, need("player", "stopped"))[0] == [("alarm", "Stopped")]
    out = port(state="disconnected", picture_size=None)
    assert port_says(out)[0] == [("unknown", "Disconnected")]
    # Another port's entry is not this port's.
    assert port_says(out, {**need("port", "disconnected"), "output_id": "HDMI-A-2"})[0] == [("unknown", "Disconnected")]
    assert port_says(out, need("port", "disconnected"))[0] == [("alarm", "Disconnected")]
    assert display_says(display(state="off"), need("display", "off"))[0] == [("alarm", "Off")]


def test_a_start_that_failed_is_said_once_with_its_numbers_and_never_as_a_token():
    """Leftover (ii) of PR 165: "Could not start fully: os:ENOSPC" on the page."""
    sizes = [node_says(failed(needed=needed, room=room))[2] for needed, room in (
        (220688384, 159383552), (1.04e9, 1.01e9), (220.4e6, 220.1e6), (2.1e9, 159383552))]
    assert sizes == [[f"Could not start fully: it stopped while preparing the Player. It needs {needs} and has {has}."]
                     for needs, has in (("221 MB", "159 MB"), ("1040 MB", "1010 MB"), ("221 MB", "220 MB"), ("2.1 GB", "0.2 GB"))]
    assert node_says(failed("os:ENOSPC", "storage"))[2] == [
        "Could not start fully: it stopped while preparing its storage. Details has the reason."]
    assert node_says(failed("node_measured_base_abi_mismatch", "handoff"))[2] == [
        "Could not start fully: the base system it started is not the one its release is made for."]


def test_every_fault_of_the_handoff_the_node_can_state_has_plain_words():
    """`materialize_handoff` refuses these once the bus environment is written, so HostCore can state them.
    Mutation probe: drop one from START_FAULTS -> fails."""
    after = inspect.getsource(node_bootstrap.materialize_handoff).split("write_bus_environment(", 1)[1]
    stated = set(re.findall(r'ValueError\("(\w+)"\)', after + inspect.getsource(node_bootstrap._marker)))
    [faults] = ask(("node", "START_FAULTS"))
    assert len(stated) == 4 and stated | {UNIT_FAILED} == set(faults)


def test_a_player_says_its_state_why_it_stopped_and_what_is_wrong_beside_it():
    assert player_says(player(since=NOW - 3600)) == ([("ok", "Running")], "Stated 13:40 UTC", [])
    assert player_says(player(state="starting_up"))[2] == ["It becomes Running by itself."]
    assert player_says(player(state="not_responding"))[2] == ["It stopped answering, and nothing restarts it by itself."]
    assert [player_says(player(state="stopped", why_stopped=why))[2] for why in ("ended", "could_not_start", "not_prepared", None)] == [
        ["It ended, and nothing restarts it by itself."], ["It could not be started."],
        ["Its software could not be prepared. See Node."], ["Nothing restarts it by itself."]]
    assert player_says(player(notes=["cannot_draw"]), need("player", "cannot_draw")) == (
        [("ok", "Running"), ("alarm", "Could not start drawing")], None,
        ["Could not start drawing: it runs, and shows nothing."])


def test_why_a_player_cannot_be_told_stands_in_the_nodes_section_unless_the_node_is_well():
    unknown = player(state="cant_tell", version=None)
    for silent in (node(reach="offline"), node(reach="cant_tell"), node(**SILENT), failed(), node(start={"step": "handoff", "failed": None})):
        assert player_says(unknown, on=silent)[2] == ["See Node."]
    assert player_says(unknown)[2] == ["The Node has not said anything about its Player yet."]
    assert player_says(player(state="cant_tell"))[2] == [
        "The part of the Node that starts the Player has stopped, so nobody can say what the Player is doing."]


def test_a_port_names_the_frame_it_feeds_and_never_how_the_frame_is():
    assert port_says(port()) == ([("ok", "Connected")], "2560 × 1440", ["Feeds Kitchen"])
    assert port_says(port(), feeds=None)[2] == ["No Frame is placed here. Connect it from a Frame's Hardware tab"]
    out = port(state="disconnected", picture_size=None)
    assert port_says(out, need("port", "disconnected"))[2] == [
        "Check the cable at both ends, and that the display has power.", "Feeds Kitchen"]
    drops = port(state="disconnected", picture_size=None, meant_off=True, display=display(state="cant_tell", drops_signal_when_off=True))
    assert port_says(drops)[2] == ["This display also does this when it is switched off.", "Feeds Kitchen"]
    silent = port(state="cant_tell", picture_size=None)
    assert port_says(silent, on=node(reach="offline"))[2] == ["See Node.", "Feeds Kitchen"]
    assert port_says(silent)[2] == ["The part of the Node that looks after its displays has stopped.", "Feeds Kitchen"]


@pytest.mark.parametrize(("layer", "reason", "line"), [
    ("port", "off_on_purpose", "No picture: it is off on purpose."),
    ("port", "no_player", "No picture: the Player has not reached this port."),
    ("port", "no_frame_placed", None),  # "No Frame is placed here" says it
    ("frame", "no_plan", "No picture: the Player has no plan from Central. See Central"),
    ("frame", "no_time", "No picture: the Player has no time from Central, so it cannot start the show. See Central"),
    ("frame", "photo_not_arrived", "No picture: the photo has not arrived."),
    ("frame", "player_cannot_draw", "No picture: see Player."),
    ("player", "not_responding", "No picture: see Player."),
    ("port", None, "No picture, and nothing on the Node says why."),
])
def test_why_nothing_is_drawn_is_one_line_naming_the_layer_that_says_why(layer, reason, line):
    _, _, says = port_says(port(no_picture={"layer": layer, "reason": reason, "overdue": True}))
    assert says == ["Feeds Kitchen", *([line] if line else [])]


def test_a_displays_word_always_says_when_it_was_asked_and_what_to_do_only_when_needed():
    asked = "when last asked, Tue 07:00"
    assert display_says(display()) == ([("ok", "On")], asked, [])
    assert display_says(display(state="off"), meant_off=True) == ([("ok", "Off")], asked, [])
    assert display_says(display(state="off"), need("display", "off")) == (
        [("alarm", "Off")], asked,
        ["Photo Wall wants it on. Switch it on with its own button or remote. Test its power"])
    assert display_says(display(state="another_input"), need("display", "another_input"))[2] == [
        "Choose this Node's input with the display's own remote."]
    assert display_says(display(state="another_input"), meant_off=True)[2] == ["It was left on, because it shows something else."]
    # It did not answer: the time is when that was heard, not its last answer's.
    assert display_says(display(state="not_responding"), need("display", "not_responding")) == (
        [("alarm", "Not responding")], "when last asked, Tue 14:39",
        ["It has answered before. Check that it has power, then test it. Test its power"])
    assert display_says(display(state="not_responding"), feeds=None)[2] == []
    silent = display(state="cant_tell", last_answered=None, last_power_change="not-supported")
    assert display_says(silent) == ([("unknown", "Can't tell")], None, ["This display has no way to say whether it is on."])
    assert display_says({**silent, "last_power_change": None})[2] == [
        "This display has not been asked yet: it is, when its power next changes."]
    # With no cable the port says why.
    assert display_says(silent, state="disconnected")[2] == []


def test_what_needs_a_person_is_named_with_its_layer_and_the_count_is_centrals():
    words = ask(*(("needs", "needWords", each) for each in (
        need("node", "too_hot"), need("player", "not_responding"), need("port", "disconnected"), need("display", "not_responding"))))
    assert words == ["Too hot", "Player: Not responding", "HDMI 1: Disconnected", "Display on HDMI 1: Not responding"]
    badges = ask(*(("needs", "countBadge", count) for count in (
        {"count": 0, "severity": None}, {"count": 1, "severity": "alarm"}, {"count": 12, "severity": "notice"}, None)))
    assert badges == [None, {"label": "1 needs you", "short": "1", "severity": "alarm"},
                      {"label": "12 need you", "short": "9+", "severity": "notice"},
                      {"label": "Can't tell", "short": "", "severity": "unknown"}]


WORKING = {"state": "working", "faults": [], "jobs": []}
OK = {"status": "ok", "reason": None}


def central_says(central, health=OK):
    [words] = ask(("central", "centralSays", central, health))
    return said(words)


def test_central_says_its_own_state_and_what_it_cannot_say_is_read_from_healthz():
    assert central_says(WORKING) == ([("ok", "Working")], None, [])
    assert central_says({**WORKING, "state": "starting"})[0] == [("notice", "Starting")]
    away = {"status": "unavailable"}
    assert central_says(None, {**away, "reason": "database unavailable"})[0] == [("alarm", "Can't reach its database")]
    assert central_says(None, {**away, "reason": "scheduler stale"})[0] == [("alarm", "Not planning the show")]
    assert central_says(None, {**away, "reason": "scheduler starting"})[0] == [("notice", "Starting")]
    assert central_says(None, {"status": "unreachable", "reason": None}) == (
        [("unknown", "Can't tell")], None, ["Central did not answer."])


def test_each_of_centrals_faults_says_what_it_means_and_a_step_of_setting_up_is_no_fault():
    frames = [{"id": "kitchen", "name": "Kitchen"}, {"id": "hall", "name": "Hall"}]
    fault = lambda code, severity="alarm", **more: {"state": "at_fault", "jobs": [],  # noqa: E731
                                                    "faults": [{"code": code, "severity": severity, **more}]}
    assert central_says(fault("job_failing", job="planning"))[2] == ["Planning what to show keeps failing."]
    assert central_says(fault("no_instructions", frames=frames)) == (
        [("alarm", "No instructions sent")], None, ["It has not told these Frames what to show: Kitchen Hall"])
    assert central_says(fault("planning_left_out", "notice", scene_id="s"))[2] == [
        "Part of the coming hour could not be worked out. Open the Scene"]
    assert central_says({**fault("hub_not_set_up", None), "state": "working"})[0] == [
        ("ok", "Working"), ("todo", "Not set up to reach Nodes")]


def test_the_top_bars_word_is_the_worst_of_the_same_state():
    at_fault = {"state": "at_fault", "jobs": [], "faults": [{"code": "nodes_unreachable", "severity": "alarm"}]}
    words = ask(*(("central", "centralWord", *given) for given in (
        (WORKING, OK, True), (at_fault, OK, True), (None, OK, False), (None, {"status": "unreachable", "reason": None}, True),
        ({**WORKING, "state": "starting"}, OK, True))))
    assert [(word["severity"], word["label"]) for word in words] == [
        ("ok", "Working"), ("alarm", "At fault"), ("ok", "Working"), ("unknown", "Can't tell"), ("notice", "Starting")]
