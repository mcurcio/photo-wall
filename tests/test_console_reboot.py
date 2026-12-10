"""A reboot request's one set of words and its "back" rule (one-pi-page S1): domain/reboot.ts
(`rebootState`, `REBOOT_WORDS`, `rebootBackAt`, `rebootSteps`), run under Node as
tests/test_console_flow.py runs domain/frame-status.ts; and the source scan that keeps the host
line's start (`hostEpoch`) in one home, nodeRead.js. Home's and the Pi page's progress, Update the
wall's rows and the Pi page's Reboots section all read these. Without Node it skips on a developer
machine, but FAILS where the checks are meant to run in full.
"""

import json
import os
import re
import subprocess
from pathlib import Path

from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const reboot = await import(process.argv[1]);
const time = await import(process.argv[2]);
time.setHouseClock({ zone: "UTC", clock: "24h" });
const record = (extra = {}) => ({ command_id: "c-1", requested_at: 3600, delivered: null, answered_at: null,
  outstanding: true, ...extra });
const status = (word, since) => ({ word, since, setup: null });
const ALLOWED = 600;
const out = {};

// --- rebootState over the four records, and its one wording.
out.states = {
  accepted: reboot.rebootState(record({ delivered: true, answered_at: 3605, outstanding: false })),
  notDelivered: reboot.rebootState(record({ delivered: false, answered_at: 3610, outstanding: false })),
  requested: reboot.rebootState(record()),
  requestedUnserved: reboot.rebootState(record({ outstanding: undefined })),
  offQueue: reboot.rebootState(record({ outstanding: false })),
};
out.words = reboot.REBOOT_WORDS;

// --- rebootBackAt: Frames report again after having been seen down; or a later host-line start.
const frames = (seenDown, statuses) => reboot.rebootBackAt({ feeds: "frames", seenDown, statuses });
const none = (sentEpoch, epochNow, readAt) => reboot.rebootBackAt({ feeds: "none", sentEpoch, epochNow, readAt });
out.back = {
  framesBack: frames(true, [status("showing", 4000), status("resting", 4100)]),
  framesNotSeenDown: frames(false, [status("showing", 4000)]),
  framesOneSilent: frames(true, [status("showing", 4000), status("cant-tell", 3900)]),
  framesNone: frames(true, []),
  noneNewStart: none("start-1", "start-2", 4200),
  noneSameStart: none("start-1", "start-1", 4200),
  noneNoLineNow: none("start-1", null, 4200),
  noneNotSentOnALine: none(null, "start-2", 4200),
  noneNewStartUnread: none("start-1", "start-2", null),
};

// --- rebootSteps: three steps, the third named by what the Pi feeds.
const steps = (r, back, readAt, feeds) => reboot.rebootSteps(r, back, readAt, feeds)
  .map((step) => [step.label, step.state, step.at ?? null, step.note ?? null]);
const accepted = record({ delivered: true, answered_at: 3605, outstanding: false });
out.steps = {
  unsent: steps(null, null, null, "frames"),
  requested: steps(record(), null, 3650, "frames"),
  notDelivered: steps(record({ delivered: false, answered_at: 3610, outstanding: false }), null, 3650, "none"),
  offQueue: steps(record({ outstanding: false }), null, 3650, "frames"),
  waitingFrames: steps(accepted, null, 3600 + ALLOWED, "frames"),
  lateFrames: steps(accepted, null, 3601 + ALLOWED, "frames"),
  lateNone: steps(accepted, null, 3601 + ALLOWED, "none"),
  // A Pi that feeds no Frame is back by its new start, judged by rebootBackAt alone.
  startedAgain: steps(accepted, none("start-1", "start-2", 3700), 3700, "none"),
  showingAgain: steps(accepted, frames(true, [status("showing", 3720)]), 3730, "frames"),
};
console.log(JSON.stringify(out));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "domain/reboot.ts").as_uri(),
         (SRC / "timeWords.js").as_uri()],
        capture_output=True, text=True, timeout=30, check=True, env={**os.environ, "TZ": "UTC"})
    return json.loads(result.stdout)


def test_each_record_has_one_state_from_centrals_record_alone():
    assert _run()["states"] == {
        "accepted": "accepted", "notDelivered": "not-delivered", "requested": "requested",
        # Anything but a served `outstanding: false` counts as outstanding.
        "requestedUnserved": "requested", "offQueue": "outcome-unknown"}


def test_each_state_has_one_wording():
    assert _run()["words"] == {
        "requested": "Requested · delivery unknown",
        "accepted": "Accepted by the Pi",
        "not-delivered": "Not delivered: the Pi had no connection to Central or did not answer",
        "outcome-unknown": "Outcome unknown: Central no longer holds it and recorded no answer",
    }


def test_a_pi_is_back_when_its_frames_report_again_or_its_host_line_starts_again():
    back = _run()["back"]
    assert back["framesBack"] == 4100            # the latest `since` of its Frames' statuses
    assert back["framesNotSeenDown"] is None     # reporting before it went down is not back
    assert back["framesOneSilent"] is None and back["framesNone"] is None
    assert back["noneNewStart"] == 4200          # the read on a new start
    assert back["noneSameStart"] is None and back["noneNoLineNow"] is None
    assert back["noneNotSentOnALine"] is None    # two starts are compared, never a clock
    assert back["noneNewStartUnread"] is None


def test_a_reboots_three_steps_and_where_each_stops():
    steps = _run()["steps"]
    assert steps["unsent"] == [["Requested", "current", None, None], ["Accepted by the Pi", "waiting", None, None],
                               ["Showing again", "waiting", None, None]]
    assert steps["requested"] == [["Requested", "done", "01:00:00", None],
                                  ["Accepted by the Pi", "current", None, None],
                                  ["Showing again", "waiting", None, None]]
    assert steps["notDelivered"][1] == [
        "Accepted by the Pi", "failed", None,
        "Not delivered: the Pi had no connection to Central or did not answer."]
    assert steps["notDelivered"][2] == ["Started again", "waiting", None, None]
    assert steps["offQueue"][1][1:] == [
        "failed", None, "Outcome unknown: Central no longer holds it and recorded no answer."]
    assert steps["waitingFrames"][2] == ["Showing again", "current", None, None]
    assert steps["lateFrames"][2] == ["Showing again", "failed", None, "no report from its Frames by 01:10."]
    assert steps["lateNone"][2] == ["Started again", "failed", None, "the Pi had not started again by 01:10."]


def test_a_pi_that_feeds_no_frame_completes_by_a_new_start_never_for_want_of_frames():
    steps = _run()["steps"]
    assert steps["startedAgain"] == [["Requested", "done", "01:00:00", None],
                                     ["Accepted by the Pi", "done", "01:00:05", None],
                                     ["Started again", "done", "01:01:40", None]]
    assert steps["showingAgain"][2] == ["Showing again", "done", "01:02:00", None]


def test_the_host_lines_start_has_one_home():
    """`hostEpoch` is defined once, in nodeRead.js; every other module imports it (one-pi-page S1)."""
    definition = re.compile(r"export\s+(?:async\s+)?function\s+hostEpoch\b|export\s+const\s+hostEpoch\b")
    homes = sorted(str(module.relative_to(SRC)) for module in SRC.rglob("*")
                   if module.suffix in {".js", ".jsx", ".ts", ".tsx"} and "node_modules" not in module.parts
                   and definition.search(module.read_text()))
    assert homes == ["nodeRead.js"]


def test_the_reboot_words_have_one_home():
    """The record's states are worded only by domain/reboot.ts: no other module spells them."""
    words = ("Accepted by the Pi", "Requested · delivery unknown", "Not delivered: the Pi had",
             "Outcome unknown: Central no longer holds it")
    spelled = sorted(str(module.relative_to(SRC)) for module in SRC.rglob("*")
                     if module.suffix in {".js", ".jsx", ".ts", ".tsx"} and "node_modules" not in module.parts
                     and not module.name.endswith(".stories.tsx")
                     and any(word in module.read_text() for word in words))
    assert spelled == ["domain/reboot.ts"]


def test_update_the_wall_judges_a_reboot_back_by_the_one_rule():
    """Update the wall's "booted" is `rebootBackAt`'s (domain/reboot.ts), never its own comparison of
    the host line's starts. Mutation probe: put `hostEpoch(node.read) !== sent.request.hostEpoch`
    back in updateWall.js -> fails."""
    source = (SRC / "updateWall.js").read_text()
    assert re.search(r'import \{[^}]*\brebootBackAt\b[^}]*\} from "\./domain/reboot\.ts";', source)
    assert re.search(r"\brebootBackAt\(", source)
    assert not re.search(r"[!=]==?\s*sent\.request\.hostEpoch|sent\.request\.hostEpoch\s*[!=]==?", source)
