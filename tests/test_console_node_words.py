"""A Node and its Player in the console's words (decision 0038, step 3): domain/node-words.ts and
domain/player-words.ts, run under Node as tests/test_console_reboot.py runs domain/reboot.ts. Each word
is an exhaustive `Record` over the generated contract, so a fault, a start step or a reason Central adds
fails the typecheck; what is held here is that every one has words of its own and what each view says
of a Node that says nothing. Without Node it skips on a developer machine, but FAILS where the checks
are meant to run in full.

Mutation probe: drop a fault from NODE_FAULTS -> the typecheck and the first test fail.
"""
import inspect
import json
import re
import subprocess
from pathlib import Path

from test_console_flow import _require_node

from appliance.boot import node_bootstrap
from appliance.kernel.node_start import UNIT_FAILED
from contracts.layers import NodeFault, PlayerStopped, PlayerWord, StartStepName

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const node = await import(process.argv[1]);
const player = await import(process.argv[2]);
const layers = (change) => ({ node: { reach: "online", version: "v1", boot: "b", kind: null, start: null, wrong: [], ...change } });
const silent = { version: null, boot: null, wrong: "cant_tell" };
const failed = (needed, room) => ({ step: "prepare_player", failed: { reason: "player_preparer.no_room",
  needed_bytes: needed, room_bytes: room } });
const nodes = { healthy: layers({}), older: layers(silent), offline: layers({ reach: "offline", ...silent }),
  unknown: layers({ reach: "cant_tell", ...silent }), unsure: layers({ wrong: "cant_tell" }) };
const each = (read) => Object.fromEntries(Object.entries(nodes).map(([name, value]) => [name, read(value)]));
const says = (state, why = null) => player.playerWords({ state, why_stopped: why });
console.log(JSON.stringify({
  faults: node.NODE_FAULTS, severities: node.NODE_FAULT_SEVERITY, steps: node.START_STEPS, stopped: player.PLAYER_STOPPED,
  start: [node.startLine(null), node.startLine({ step: "done", failed: null }), node.startLine({ step: "prepare_player", failed: null }),
    node.startLine(failed(3e9, 2e9)), node.startLine(failed(null, null))],
  sizes: [[220688384, 159383552], [1.04e9, 1.01e9], [220.4e6, 220.1e6], [2.1e9, 159383552]].map(([needed, room]) =>
    node.startLine(failed(needed, room))),
  handoffFaults: node.START_FAULTS,
  handoff: node.startLine({ step: "handoff", failed: { reason: "node_measured_base_abi_mismatch", needed_bytes: null, room_bytes: null } }),
  notOffered: each(node.rebootNotOffered), why: each(node.nodeUnknownWhy),
  player: [says("stopped", "not_prepared"), says("stopped", "could_not_start"), says("stopped", "ended"), says("stopped"), says("running")],
  words: player.PLAYER_WORDS,
}));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "domain/node-words.ts").as_uri(),
         (SRC / "domain/player-words.ts").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_every_fault_start_step_and_reason_has_words_of_its_own():
    out = _run()
    assert out["faults"] == {
        "too_hot": "Too hot", "low_power": "Low power", "storage_low": "Storage low", "clock_not_set": "Clock not set",
        "start_failed": "Could not start fully", "part_stopped": "Part of its software stopped"}
    assert set(out["faults"]) == set(out["severities"]) == {fault.value for fault in NodeFault}
    assert set(out["steps"]) == {step.value for step in StartStepName}
    assert [name for name, words in out["steps"].items() if words is None] == ["done"]
    assert set(out["stopped"]) == {why.value for why in PlayerStopped}
    assert set(out["words"]) == {word.value for word in PlayerWord}


def test_the_start_is_said_while_it_is_not_done_and_a_failed_one_with_its_numbers():
    assert _run()["start"] == [None, None, "Starting: preparing the Player", "Could not start fully: needs 3 GB, has 2 GB",
                               "Could not start fully: player_preparer.no_room"]


def test_a_shortfall_never_reads_as_two_equal_sizes():
    """The first pair is a Player image on the test Node, 2026-12-10: "needs 0.2 GB, has 0.2 GB"."""
    assert [line.removeprefix("Could not start fully: ") for line in _run()["sizes"]] == [
        "needs 221 MB, has 159 MB", "needs 1040 MB, has 1010 MB", "needs 221 MB, has 220 MB", "needs 2.1 GB, has 0.2 GB"]


def test_every_fault_of_the_handoff_the_node_can_state_has_plain_words():
    """`materialize_handoff` refuses these once the bus environment is written, so HostCore can state them.
    Mutation probe: drop one from START_FAULTS -> fails."""
    out = _run()
    after = inspect.getsource(node_bootstrap.materialize_handoff).split("write_bus_environment(", 1)[1]
    stated = set(re.findall(r'ValueError\("(\w+)"\)', after + inspect.getsource(node_bootstrap._marker)))
    assert len(stated) == 4 and stated | {UNIT_FAILED} == set(out["handoffFaults"])
    assert out["handoff"] == "Could not start fully: the base system it started is not the one its release is made for"


def test_a_stopped_player_says_why():
    assert _run()["player"] == ["Stopped: its software could not be prepared", "Stopped: could not start",
                                "Stopped: it ended", "Stopped", "Running"]


def test_reboot_is_not_offered_to_a_node_that_states_no_start_and_says_why():
    out = _run()
    assert out["notOffered"]["healthy"] is None and out["notOffered"]["unsure"] is None
    # Acceptance 8 and "Node on the released version": online and silent needs an Install first.
    assert "Give it this release first (Install)" in out["notOffered"]["older"]
    assert "Install" not in out["notOffered"]["offline"] and "Install" not in out["notOffered"]["unknown"]
    assert out["why"]["healthy"] is None and all(out["why"][name] for name in ("older", "offline", "unknown", "unsure"))
