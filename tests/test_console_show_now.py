"""The Show-now flow's pure parts (flow design §6 frozen surface, §7 J7; bead 5):
`coveringPriority` and its helpers in showState.js, showNowModel.js (steps, keys,
seed and the activation key's rules) and Check now's receipt (useSourceCheck.js), run under Node as tests/test_console_flow.py runs
the flow kit. Without Node it skips on a developer machine, but FAILS where the checks
are meant to run in full (`CI` or `PHOTO_WALL_BROWSER_TESTS` set).
"""

import json
import subprocess
from pathlib import Path

from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const show = await import(process.argv[1]);
const model = await import(process.argv[2]);
const check = await import(process.argv[3]);
const time = await import(process.argv[4]);
time.setHouseClock({ zone: "UTC", clock: "24h" });
const out = {};

// Served Runs in admission order (central/runtime.py `_view`: sorted by `order`).
const run = (run_id, scene_id, priority, frames, extra = {}) => ({
  run_id, scene_id, priority, root_id: run_id, parent_id: null, phase: "body",
  participants: frames.map((frame) => `frame:${frame}`), children: [], ...extra });
const snapshot = { inventory: { frames: [{ id: "lobby", name: "Lobby" }, { id: "hall", name: "Hall" }] }, runtime: { current: { runs: [
  run("r-low", "low", 1, ["lobby"]),
  run("r-high", "high", 5, ["hall"]),
  run("r-later", "later", 5, ["lobby", "hall"]),
  run("r-ended", "ended", 9, ["lobby"], { phase: "completed" }),
  run("r-child", "child", 8, ["lobby"], { parent_id: "r-low", root_id: "r-low" }),
  run("r-outro", "outro", 3, ["den"], { phase: "outro" }),
  run("r-negative", "negative", -2, ["attic"]),
] } } };

out.covering = [
  show.coveringPriority(snapshot, ["lobby"]),
  show.coveringPriority(snapshot, ["hall", "lobby"]),
  show.coveringPriority(snapshot, ["den"]),
  show.coveringPriority(snapshot, ["attic"]),
  show.coveringPriority(snapshot, ["garage"]),
  show.coveringPriority(snapshot, []),
  show.coveringPriority(null, ["lobby"]),
];
out.runs = show.coveringRuns(snapshot, ["lobby", "hall"]).map(({ run, frames }) => [run.run_id, frames]);
out.underneath = [
  show.underneathSentence(snapshot, ["lobby", "hall"], 5),
  show.underneathSentence(snapshot, ["lobby", "hall"], 2),
  show.underneathSentence(snapshot, ["lobby"], 0),
];
// A Scene that protects frames is refused below a higher covering Run
// (central/runtime.py `_protected_conflict`: `protection_not_visible`).
out.refused = [
  show.underneathSentence(snapshot, ["lobby", "hall"], 2, ["lobby"]),
  show.underneathSentence(snapshot, ["lobby", "hall"], 2, ["lobby", "hall"]),
  show.underneathSentence(snapshot, ["lobby", "hall"], 5, ["lobby", "hall"]),
  show.underneathSentence(snapshot, ["lobby"], 0, ["attic"]),
];
// A live Run whose Scene protects a frame refuses the activation at ANY priority
// (central/runtime.py `_protected_conflict`: `protected_frames`, no force).
const guarded = { inventory: snapshot.inventory, runtime: { ...snapshot.runtime, protected_frames: { "r-high": ["frame:hall"] } } };
out.protecting = {
  runs: show.protectingRuns(guarded, ["lobby", "hall"]).map(({ run, frames }) => [run.run_id, frames]),
  sentences: [
    show.underneathSentence(guarded, ["lobby", "hall"], 9),
    show.underneathSentence(guarded, ["hall"], 0, ["hall"]),
    show.underneathSentence(guarded, ["lobby"], 9),
  ],
};
out.protectedFrames = [
  show.sceneProtectedFrames({ protect_frames: true,
    contributions: [{ target: "frame:b" }, { target: "actuator:x" }],
    outro_contributions: [{ target: "frame:a" }],
    children: [{ scene: { contributions: [{ target: "frame:c" }] } }] }),
  show.sceneProtectedFrames({ contributions: [{ target: "frame:a" }],
    children: [{ scene: { protect_frames: true, contributions: [{ target: "frame:c" }] } }] }),
  show.sceneProtectedFrames({ contributions: [{ target: "frame:a" }] }),
  show.sceneProtectedFrames(undefined),
];
out.sceneFrames = [
  show.sceneFrames({ contributions: [{ target: "frame:b" }, { target: "actuator:x" }],
                     outro_contributions: [{ target: "frame:a" }],
                     children: [{ scene: { contributions: [{ target: "frame:c" }, { target: "frame:b" }] } }] }),
  show.sceneFrames(undefined),
];
out.sceneSourceRefs = [
  show.sceneSourceRefs({
    contributions: [{ target: "frame:b", source_refs: ["z:2", "a:1"] },
                    { target: "actuator:x" }],
    outro_contributions: [{ target: "frame:a", source_refs: ["a:1", "outro:1"] }],
    children: [{ scene: {
      contributions: [{ target: "frame:c", source_refs: ["child:1", "z:2"] }],
      children: [{ scene: { outro_contributions: [
        { target: "frame:d", source_refs: ["nested:1"] }] } }],
    } }],
  }),
  show.sceneSourceRefs({ contributions: [{ target: "frame:a", asset_refs: ["fixed-photo"] }] }),
  show.sceneSourceRefs(undefined),
];
out.authoredMedia = [
  show.sceneHasAuthoredMedia({ contributions: [{ target: "frame:a", asset_refs: ["fixed"] }] }),
  show.sceneHasAuthoredMedia({ children: [{ scene: {
    outro_contributions: [{ target: "frame:a", asset_refs: ["fixed"] }] } }] }),
  show.sceneHasAuthoredMedia({ contributions: [{ target: "frame:a", source_refs: ["live:1"] }] }),
  show.sceneHasAuthoredMedia(undefined),
];
// Check now's receipt (useSourceCheck.js): it lasts while the served check is the one it was
// asked from, and ends when Central serves another, never by the browser's clock.
const before = { state: "complete", at: 100 };
const asked = (result) => check.sourceCheckResult(result, before);
out.checkFeedback = {
  unknown: check.sourceCheckMessage(asked({ ok: false, status: 503 }), before),
  failed: check.sourceCheckMessage(asked({ ok: false, status: 404, error: "source_unknown" }), before),
  requested: check.sourceCheckMessage(asked({ ok: true, status: 202 }), before),
  equal: check.sourceCheckMessage(asked({ ok: true, status: 202 }), { state: "complete", at: 100 }),
  started: check.sourceCheckMessage(asked({ ok: true, status: 202 }),
    { state: "checking", seen_so_far: 0, started_at: 150, last_complete_at: 100 }),
  completed: check.sourceCheckMessage(asked({ ok: true, status: 202 }), { state: "complete", at: 160 }),
};

// The flow's shape.
out.steps = model.SHOW_STEPS.map((step) => step.id);
out.fieldSteps = ["scene", "priority", "repeat"].map((field) => model.SHOW_FIELD_STEP[field]);
out.advanced = [...model.SHOW_ADVANCED_FIELDS].sort();
const K = model.SHOW_KEYS;
out.keys = [
  K.fromRoute({ section: "now", flow: "show", step: "review" }),
  K.fromRoute({ section: "now" }),
  K.fromRoute({ section: "scenes", flow: "new", step: "kind" }),
];
out.route = K.toRoute("new", "scene");
out.first = K.firstStep("new");

// The seed and the activation key.
let minted = 0;
const mint = () => `key-${++minted}`;
const definitions = { evening: { scene_id: "evening" } };
out.seedRecent = model.seedShowNow("evening", definitions, mint)();
out.seedGone = model.seedShowNow("ghost", definitions, mint)();
out.seedNone = model.seedShowNow(null, definitions, mint)();
const value = { sceneId: "evening", priority: 3, repeat: "ignore", activationKey: "kept" };
out.same = model.editActivation({ repeat: "ignore" }, mint)(value);
out.repeat = model.editActivation({ repeat: "restart" }, mint)(value);
out.scene = model.editActivation({ sceneId: "morning" }, mint)(value);
out.priority = model.editActivation({ priority: "4" }, mint)(value);
// How an answer to the activation ends the flow.
const answer = (status, error = null) => model.activationAnswer(
  { ok: status >= 200 && status < 300, status, error, data: null });
out.answers = [
  model.activationAnswer(null),
  answer(503),
  answer(200),
  answer(409, "some_conflict"),
  answer(422, "invalid_command"),
  answer(401, "unauthorized"),
  answer(403, "origin_mismatch"),
  answer(403, "request_unmarked"),
  answer(422, "invalid_request"),
  answer(404),
  answer(404, "unknown_scene"),
  answer(422, "frames_not_in_scene"),
  answer(409, "no_night_off"),
  answer(422, "invalid_show_now"),
];
// Decision 0036, As built: slice 3: the chosen Frames, How long and the request.
const scene = ["den", "hall", "kitchen"];
const draft = (extra) => ({ ...value, frames: null, target: null, howLong: "after", ...extra });
out.chosen = [
  model.chosenFrames(draft(), scene),
  model.chosenFrames(draft({ target: "hall" }), scene),
  model.chosenFrames(draft({ target: "attic" }), scene),
  model.chosenFrames(draft({ frames: ["kitchen", "attic", "den"] }), scene),
  model.chosenFrames(draft({ frames: [] }), scene),
];
out.toggled = [model.toggledFrames(["den", "hall"], "hall"), model.toggledFrames(["den"], "kitchen")];
out.framesWords = [
  model.framesWords(["hall"], scene), model.framesWords(["hall", "kitchen"], scene),
  model.framesWords(scene, scene), model.framesWords(["den", "hall"], ["den", "hall"]),
  model.framesWords(["den", "hall", "kitchen"], [...scene, "attic"]),
];
out.problems = [model.framesProblems([]), model.framesProblems(["hall"])];
const H = 3600, NOW = 1_800_000_000;   // 2027-01-15 08:00 UTC
const tonight = { now: NOW, night_off: NOW + 15 * H };
const none = { now: NOW, night_off: null };
out.options = [model.howLongOptions(tonight, H), model.howLongOptions(none, 2 * H), model.howLongOptions(null, H)];
out.howLong = [
  model.shownHowLong(draft({ howLong: "night-off" }), none),
  model.shownHowLong(draft({ howLong: "night-off" }), tonight),
  model.shownHowLong(draft({ howLong: "until-stopped" }), none),
];
out.ends = [model.endAt("after", tonight, H), model.endAt("night-off", tonight, H),
            model.endAt("until-stopped", tonight, H), model.endAt("after", null, H)];
out.rows = [model.howLongWords("after", NOW + H, H), model.howLongWords("until-stopped", null, H),
            model.howLongWords("after", null, 1800)];
out.labels = [model.showLabel("after", NOW + H, H), model.showLabel("night-off", NOW + 15 * H, H),
              model.showLabel("until-stopped", null, H), model.showLabel("after", NOW + 2 * H, 2 * H)];
out.bodies = [
  model.showNowBody(draft(), { frames: ["hall"], howLong: "after", seconds: H, priority: 3 }),
  model.showNowBody(draft(), { frames: ["hall", "den"], howLong: "night-off", seconds: H, priority: 0 }),
];
out.started = [model.startedSentence("garden", "hall and kitchen", NOW + H),
               model.startedSentence("garden", "hall", null)];
out.lengths = [900, 1800, 3600, 7200, 5400].map(model.lengthWords);
out.shown = [
  model.shownPriority({ ...value, priority: null }, 5),
  model.shownPriority(value, 5),
  model.shownPriority({ ...value, priority: "" }, 5),
];
console.log(JSON.stringify(out));
"""


def test_covering_priority_and_the_show_now_model():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--",
         (SRC / "showState.js").as_uri(), (SRC / "showNowModel.js").as_uri(),
         (SRC / "useSourceCheck.js").as_uri(), (SRC / "timeWords.js").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    out = json.loads(result.stdout)

    # The highest priority among the LIVE ROOT Runs covering any of the frames; 0 when
    # none does. An ended Run (9) and a child Run (8) never count; an outro still does;
    # a negative priority (the Default Scene's, -1) asks 0, the lowest Central accepts, which
    # is above it. Max, not max + 1: at equal priority the later admission is on top
    # (central/runtime.py `Intent.precedence`).
    assert out["covering"] == [5, 5, 3, 0, 0, 0, 0]
    # Highest first; at equal priority the later admission first. Each with its frames.
    assert out["runs"] == [
        ["r-later", ["lobby", "hall"]], ["r-high", ["hall"]], ["r-low", ["lobby"]]]
    assert out["underneath"] == [
        None,
        "At priority 2 this stays underneath the Run of later (priority 5) on Lobby, Hall; "
        "and the Run of high (priority 5) on Hall.",
        "At priority 0 this stays underneath the Run of later (priority 5) on Lobby; "
        "and the Run of low (priority 1) on Lobby.",
    ]
    # A Run protecting one of the frames refuses the activation at any priority, before
    # anything else is said; a Run protecting none of them changes nothing.
    assert out["protecting"] == {
        "runs": [["r-high", ["hall"]]],
        "sentences": [
            "Central will refuse this at any priority: Hall is protected by the Run of high.",
            "Central will refuse this at any priority: Hall is protected by the Run of high.",
            None]}
    # A protecting Scene below a higher covering Run is refused, not "underneath": each
    # refusing Run is named with the protected frames it covers, and the priority that
    # would be accepted.
    assert out["refused"] == [
        "At priority 2 Central will refuse this: it protects Lobby, which the Run of later "
        "(priority 5) covers. Use priority at least 5.",
        "At priority 2 Central will refuse this: it protects Lobby, Hall, which the Run of "
        "later (priority 5) covers, and Hall, which the Run of high (priority 5) covers. "
        "Use priority at least 5.",
        None,
        "At priority 0 this stays underneath the Run of later (priority 5) on Lobby; "
        "and the Run of low (priority 1) on Lobby.",
    ]
    # The frames a Scene protects (central/runtime.py `Scene.protected_frames`): all of
    # its frames when it protects them, else its children's protected frames.
    assert out["protectedFrames"] == [["a", "b", "c"], ["c"], [], []]
    # A Scene reaches its own, its outro's and its children's frames.
    assert out["sceneFrames"] == [["a", "b", "c"], []]
    assert out["sceneSourceRefs"] == [["a:1", "child:1", "nested:1", "outro:1", "z:2"], [], []]
    assert out["authoredMedia"] == [True, True, False, False]
    requested = "Check requested. Photos keep playing while Photo Wall reads Immich."
    assert out["checkFeedback"] == {
        "unknown": "The request's outcome is unknown. Look at the Source's state before asking again.",
        "failed": "Check request failed: source unknown.",
        "requested": requested,
        "equal": requested,       # the same served check: the receipt stays
        "started": None,          # a new check: the Source's state takes over
        "completed": None,
    }

    assert out["steps"] == ["scene", "review"]
    assert out["fieldSteps"] == ["scene", "review", "review"]
    assert out["advanced"] == ["priority", "repeat"]
    assert out["keys"] == ["new", None, None]
    assert out["route"] == {"section": "now", "flow": "show", "step": "scene"}
    assert out["first"] == "scene"

    # The seed: the recent Scene while it is stored, the priority on its default, "Leave
    # it running" and a fresh key.
    assert out["seedRecent"] == {
        "sceneId": "evening", "priority": None, "repeat": "ignore", "activationKey": "key-1",
        "frames": None, "target": None, "howLong": "after"}
    assert out["seedGone"]["sceneId"] == "" and out["seedNone"]["sceneId"] == ""
    # A change to the form mints a new key; the value it already has changes nothing.
    # A new Scene puts the priority back on its default.
    assert out["same"] is None
    assert out["repeat"] == {"repeat": "restart", "activationKey": "key-4"}
    assert out["scene"] == {"priority": None, "frames": None, "sceneId": "morning", "activationKey": "key-5"}
    assert out["priority"] == {"priority": "4", "activationKey": "key-6"}
    assert out["shown"] == [5, 3, ""]

    # An answer ends the flow only when Central's Runtime gave it (an Admission, or a
    # refusal of the command); one refused before the Runtime (the session, the origin,
    # the request) keeps the draft and its key, as no answer does.
    kept = "kept"
    # Central's refusals about the Scene, its Frames or its end end the flow (words: REFUSAL_WORDS);
    # a body Central cannot read keeps the draft.
    assert [a["kind"] for a in out["answers"]] == [
        "unknown", "unknown", "known", "known", "known", kept, kept, kept, kept, kept,
        "known", "known", "known", kept]
    assert out["answers"][5]["text"] == (
        "Not started: the session ended. Sign in again, then try again.")
    assert out["answers"][6]["text"] == out["answers"][7]["text"] == (
        "Not started: Central refused the request from this page. Reload the console from "
        "the address you signed in at, then try again.")
    assert out["answers"][8]["text"] == "Not started: invalid_request. Nothing reached Central."
    assert out["answers"][9]["text"] == "Not started: HTTP 404. Nothing reached Central."
    assert out["answers"][13]["text"] == (
        "Not started: Central could not read the request. Nothing reached the wall.")

    # The chosen Frames: every Frame of the Scene, the route's Frame alone when the Scene reaches
    # it, else the ticked ones still among the Scene's, in its order.
    assert out["chosen"] == [["den", "hall", "kitchen"], ["hall"], ["den", "hall", "kitchen"],
                             ["den", "kitchen"], []]
    assert out["toggled"] == [["den"], ["den", "kitchen"]]
    assert out["framesWords"] == ["hall", "hall and kitchen", "all 3 of its Frames", "den and hall",
                                  "den, hall and kitchen"]
    assert out["problems"] == [[{"field": "frames", "message": "Choose at least one Frame.", "immediate": True}], []]
    # How long: "Until Night off" absent, never disabled, without one; the button follows it.
    assert out["options"] == [
        [{"value": "after", "label": "For 1 hour"}, {"value": "night-off", "label": "Until Night off, 23:00"},
         {"value": "until-stopped", "label": "Until I stop it"}],
        [{"value": "after", "label": "For 2 h"}, {"value": "until-stopped", "label": "Until I stop it"}],
        [{"value": "after", "label": "For 1 hour"}, {"value": "until-stopped", "label": "Until I stop it"}]]
    assert out["howLong"] == ["after", "night-off", "until-stopped"]
    assert out["ends"] == [1_800_003_600, 1_800_054_000, None, None]
    assert out["rows"] == ["Until 09:00", "Until I stop it", "For 30 min"]
    assert out["labels"] == ["Show for 1 hour", "Show until 23:00", "Show until I stop it", "Show for 2 h"]
    assert out["bodies"] == [
        {"scene_id": "evening", "activation_id": "kept", "frame_ids": ["hall"],
         "end": {"kind": "after", "seconds": 3600}, "priority": 3, "repeat": "ignore"},
        {"scene_id": "evening", "activation_id": "kept", "frame_ids": ["hall", "den"],
         "end": {"kind": "night-off"}, "priority": 0, "repeat": "ignore"}]
    assert out["started"] == ["Showing “garden” on hall and kitchen until 09:00.",
                              "Showing “garden” on hall until you stop it."]
    assert out["lengths"] == ["15 min", "30 min", "1 hour", "2 h", "90 min"]
