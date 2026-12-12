"""A Reboot in the console's words (decision 0038, step 3): domain/reboot.ts (`rebootSteps`,
`rebootWords`, `rebootOutstanding`, `rebootNamed`) and the rule it shares with Restart Player
(domain/ask-steps.ts), run under Node as tests/test_console_flow.py runs domain/frame-status.ts. How a
reboot stands is Central's judgement (tests/test_pi_reboot_progress.py); the console only words it.
Home's and the Pi page's progress, the Node section and Update the wall's rows all read these. Without
Node it skips on a developer machine, but FAILS where the checks are meant to run in full.

Mutation probes: stop another version at its last step -> "Online again" reads as not happened,
fails; compare a time with CONSTANTS.NODE_REBOOT_SECONDS in the console -> the source scan
fails.
"""

import json
import os
import subprocess
from pathlib import Path

from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const reboot = await import(process.argv[1]);
const time = await import(process.argv[2]);
time.setHouseClock({ zone: "UTC", clock: "24h" });
const view = (times, extra = {}) => ({ request_id: "c-1", by: "person:matt", reason: "console/2026-12-10", version: null,
  state: "in_progress", failure: null,
  steps: ["asked", "accepted", "online_again"].map((step, index) => ({ step, at: times[index] ?? null })), ...extra });
const views = {
  asked: view([3600]),
  accepted: view([3600, 3605]),
  late: view([3600, 3605], { state: "late" }),
  lateUnanswered: view([3600], { state: "late" }),
  done: view([3600, 3605, 3700], { state: "done" }),
  notDelivered: view([3600], { state: "failed", failure: "not_delivered" }),
  notPossible: view([3600], { state: "failed", failure: "reboot_not_possible" }),
  installNotDelivered: view([3600], { state: "failed", failure: "not_delivered", version: "v2.2.0" }),
  otherVersion: view([3600, 3605, 3700], { state: "failed", failure: "other_version", version: "v2.2.0" }),
};
const steps = (value) => reboot.rebootSteps(value).map((step) => [step.label, step.state, step.at ?? null, step.note ?? null]);
const each = (read) => Object.fromEntries(Object.entries(views).map(([name, value]) => [name, read(value)]));
console.log(JSON.stringify({
  unserved: steps(null), steps: each(steps), words: each(reboot.rebootWords), outstanding: each(reboot.rebootOutstanding),
  late: [reboot.rebootLate(true), reboot.rebootLate(false)],
  named: [reboot.rebootNamed({ reboot: views.done }, "c-1")?.state ?? null, reboot.rebootNamed({ reboot: views.done }, "c-2"),
    reboot.rebootNamed({ reboot: null }, "c-1"), reboot.rebootNamed(null, "c-1")],
}));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "domain/reboot.ts").as_uri(),
         (SRC / "timeWords.js").as_uri()],
        capture_output=True, text=True, timeout=30, check=True, env={**os.environ, "TZ": "UTC"})
    return json.loads(result.stdout)


ASKED, ACCEPTED = ["Asked", "done", "01:00:00", None], ["Accepted", "done", "01:00:05", None]


def test_a_reboots_three_steps_carry_centrals_times():
    out = _run()
    assert out["unserved"] == [["Asked", "current", None, None], ["Accepted", "waiting", None, None],
                               ["Online again", "waiting", None, None]]
    steps = out["steps"]
    assert steps["asked"] == [ASKED, ["Accepted", "current", None, None], ["Online again", "waiting", None, None]]
    assert steps["accepted"] == [ASKED, ACCEPTED, ["Online again", "current", None, None]]
    assert steps["done"] == [ASKED, ACCEPTED, ["Online again", "done", "01:01:40", None]]
    # Late changes words only: the step is still awaited, since a late answer still ends it.
    assert steps["late"] == steps["accepted"] and steps["lateUnanswered"] == steps["asked"]


def test_a_reboot_that_failed_stops_at_the_step_that_did_not_happen_and_says_why():
    steps = _run()["steps"]
    waiting = ["Online again", "waiting", None, None]
    assert steps["notDelivered"] == [ASKED, ["Accepted", "failed", None, "The Node did not answer."], waiting]
    assert steps["notPossible"] == [ASKED, ["Accepted", "failed", None, "The Node could not reboot."], waiting]
    # An Install that did not reach the Node loses nothing.
    assert steps["installNotDelivered"][1] == [
        "Accepted", "failed", None, "The Node did not answer. It takes this version at its next power cycle."]
    # It started again, so every step happened; what came of it is said once, beside them.
    assert steps["otherVersion"] == [ASKED, ACCEPTED, ["Online again", "done", "01:01:40", "Started on another version."]]


def test_how_a_reboot_stands_in_a_few_words():
    assert _run()["words"] == {
        "asked": "Asked", "accepted": "Accepted", "late": "Has not come back", "lateUnanswered": "Has not come back",
        "done": "Online again", "notDelivered": "The Node did not answer", "notPossible": "The Node could not reboot",
        "installNotDelivered": "The Node did not answer", "otherVersion": "Started on another version"}


def test_a_late_reboot_of_a_node_that_never_names_its_start_cannot_be_told():
    """Its Install took it to a release from before 0038: a link that is back is no proof that it
    restarted (0038, choice 5), and "Has not come back" would be as wrong as "Online again"."""
    untold, late = _run()["late"]
    assert (untold["severity"], untold["label"]) == ("unknown", "Can't tell") and "does not say when it starts" in untold["why"]
    assert late["label"] == "Has not come back"


def test_only_an_unanswered_reboot_in_progress_is_outstanding():
    """Past the limit Central's own refusal decides, never the console."""
    assert [name for name, held in _run()["outstanding"].items() if held] == ["asked"]


def test_a_request_is_read_only_as_itself():
    assert _run()["named"] == ["done", None, None, None]


def _sources():
    return {str(module.relative_to(SRC)): module.read_text() for module in SRC.rglob("*")
            if module.suffix in {".js", ".jsx", ".ts", ".tsx"} and "node_modules" not in module.parts
            and not module.name.endswith(".stories.tsx") and "generated" not in module.parts}


def test_the_reboot_words_have_one_home():
    """A reboot's steps and failures are worded only by domain/reboot.ts: no other module spells them."""
    words = ("Online again", "The Node did not answer", "The Node could not reboot", "Started on another version")
    assert [name for name, source in _sources().items() if any(word in source for word in words)] == ["domain/reboot.ts"]


def test_the_console_judges_no_reboot_itself():
    """Acceptance 7, and the late limit is Central's: no module keeps the old judges or a limit of its
    own. Mutation probe: `readAt > asked + CONSTANTS.NODE_REBOOT_SECONDS` in reboot.ts -> fails."""
    gone = ("rebootBackAt", "hostEpoch", "reboot_commands", "seenDown", "NODE_REBOOT_SECONDS", "REBOOT_ALLOWED_SECONDS")
    assert {name: [word for word in gone if word in source] for name, source in _sources().items()
            if any(word in source for word in gone)} == {}
