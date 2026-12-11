"""The console's words for a Node's Player and its Restart (domain/player-words.ts,
domain/restart-words.ts; decision 0038), run under Node. That every code has a word is the typecheck's;
here: when Restart Player is offered, why a Player reads Can't tell, and how a restart's steps read."""

import json
import subprocess
from pathlib import Path

from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const words = await import(process.argv[1]);
const restart = await import(process.argv[2]);
const layers = (reach, state, version = null, node = {}) => ({ node: { reach, version: null, boot: null, start: null, ...node },
  player: { state, notes: [], version, since: null } });
const out = {};
out.offered = [
  layers("online", "running", "1.0"), layers("online", "stopped", "1.0"), layers("online", "cant_tell", "1.0"),
  layers("online", "cant_tell"), layers("offline", "cant_tell"), layers("cant_tell", "cant_tell"),
].map(words.restartOffered);
out.unknown = [
  layers("online", "running", "1.0"), layers("offline", "cant_tell"), layers("cant_tell", "cant_tell"),
  layers("online", "cant_tell"), layers("online", "cant_tell", "1.0"),
  layers("online", "cant_tell", null, { boot: "b", start: { step: "handoff", failed: { reason: "x", needed_bytes: null, room_bytes: null } } }),
  layers("online", "cant_tell", null, { boot: "b", start: { step: "handoff", failed: null } }),
].map(words.playerUnknown);
const view = (state, failure, at) => ({ request_id: "r", by: "console", state, failure,
  steps: Object.keys(restart.RESTART_STEPS).map((step, index) => ({ step, at: at[index] ?? null })) });
const read = (...given) => restart.restartSteps(...given).map((step) => [step.label, step.state, step.at != null]);
out.steps = {
  asked: read(null),
  refused: read(null, "no"),
  starting: read(view("in_progress", null, [1, 2, 3])),
  late: read(view("late", null, [1, 2])),
  done: read(view("done", null, [1, 2, 3, 4])),
  notStopped: read(view("failed", "could_not_stop", [1])),
  notStarted: read(view("failed", "could_not_start", [1, 2])),
  endedUndated: read(view("failed", "new_run_stopped", [1])),
};
out.note = restart.restartSteps(view("failed", "could_not_stop", [1])).find((step) => step.state === "failed").note;
console.log(JSON.stringify(out));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "domain/player-words.ts").as_uri(),
         (SRC / "domain/restart-words.ts").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_restart_player_is_offered_for_any_player_the_node_speaks_of_and_never_for_one_out_of_reach():
    assert _run()["offered"] == [True, True, True, False, False, False]


def test_cant_tell_says_why_and_only_cant_tell_does():
    running, offline, central_side, nothing_said, nobody_speaks, not_started, not_yet = _run()["unknown"]
    assert running is None
    assert offline.startswith("Central does not reach the Node")
    assert central_side == "Central cannot tell whether it reaches the Node."
    assert "older release" in nothing_said and "older release" not in nobody_speaks
    # A Node that speaks for itself is not on an older release, whatever it says of its Player.
    assert not_started == "The Node could not start fully, so it cannot tell what its Player is doing."
    assert not_yet == "The Node has not said anything about its Player yet."


def test_a_restarts_steps_show_what_was_reported_and_where_it_stopped():
    out = _run()
    done, dated = "done", True
    assert out["steps"] == {
        "asked": [["Asked", "current", False], ["Stopped", "waiting", False], ["Starting up", "waiting", False],
                  ["Running", "waiting", False]],
        "refused": [["Asked", "failed", False], ["Stopped", "waiting", False], ["Starting up", "waiting", False],
                    ["Running", "waiting", False]],
        "starting": [["Asked", done, dated], ["Stopped", done, dated], ["Starting up", done, dated],
                     ["Running", "current", False]],
        "late": [["Asked", done, dated], ["Stopped", done, dated], ["Starting up", "current", False],
                 ["Running", "waiting", False]],
        "done": [["Asked", done, dated], ["Stopped", done, dated], ["Starting up", done, dated],
                 ["Running", done, dated]],
        "notStopped": [["Asked", done, dated], ["Stopped", "failed", False], ["Starting up", "waiting", False],
                       ["Running", "waiting", False]],
        "notStarted": [["Asked", done, dated], ["Stopped", done, dated], ["Starting up", "failed", False],
                       ["Running", "waiting", False]],
        # The Player that was started failed: it got that far, whatever was recorded on the way.
        "endedUndated": [["Asked", done, dated], ["Stopped", done, False], ["Starting up", done, False],
                         ["Running", "failed", False]],
    }
    assert out["note"] == "The Player could not be stopped, so nothing was started."
