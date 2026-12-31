"""A Node's equipment writes (one-pi-page S2, .claude/runs/one-pi-page/SPEC.md §5): domain/equipment.ts
`dialogOutcome` and equipmentApi.js's answers per verb, run under Node with `fetch` stubbed (as
tests/test_console_fleet_commands.py runs fleetCommands.js), and the source scans that keep the
Disconnect in its one home (domain/hdmi-port.tsx) and Identify out of the console (decision 0038). The browser half is
tests/browser/test_operator_binding_browser.py (the Frame page's Hardware tab).

Mutation probes: map `already` to null in `dialogOutcome` -> the outcome case fails; answer
`message: ""` for `changed` -> the words case fails; offer Identify
anywhere, or import ConfirmAction.jsx in BindingFacet.jsx again -> the scans fail.
"""

import json
import re
import subprocess
from pathlib import Path

from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const api = await import(process.argv[1]);
const { dialogOutcome } = await import(process.argv[2]);
const out = {};

// --- dialogOutcome: done closes, refused stays open with its words, the rest end the dialog.
out.outcome = [
  dialogOutcome({ outcome: "done" }),
  dialogOutcome({ outcome: "refused", code: "x", message: "Refused words." }),
  dialogOutcome({ outcome: "already", code: "not_bound", message: "Already done." }),
  dialogOutcome({ outcome: "changed", code: "binding_generation_conflict", message: "Changed words." }),
  dialogOutcome({ outcome: "unknown", code: null, message: "Unknown words." }),
];

// --- equipmentApi.js: each verb's answer to each kind of reply.
let reply;
const sent = [];
globalThis.fetch = async (url, init) => {
  sent.push({ url, method: init.method, body: init.body === undefined ? null : JSON.parse(init.body) });
  return reply();
};
const answer = (status, error) => () => new Response(
  error === undefined ? "" : JSON.stringify({ error }), { status });
const thrown = () => { throw new TypeError("network"); };
const replies = {
  ok: answer(200),
  conflict: answer(409, "binding_generation_conflict"),
  notBound: answer(404, "not_bound"),
  unknownFrame: answer(404, "unknown_frame"),
  taken: answer(409, "output_already_bound"),
  bound: answer(409, "node_bound"),
  gone: answer(404, "unknown_output"),
  disconnected: answer(409, "output_disconnected"),
  other: answer(422, "something_else"),
  gateway: () => new Response("<h1>Bad Gateway</h1>", { status: 502 }),
  thrown,
};
const verbs = {
  bind: () => api.bind("f-1", "device-1", "HDMI-A-1", 4),
  unbind: () => api.unbind("f-1", 4),
  retire: () => api.retireNode("device-1"),
};
out.answers = {};
for (const [verb, call] of Object.entries(verbs)) {
  out.answers[verb] = {};
  for (const [name, r] of Object.entries(replies)) {
    reply = r;
    out.answers[verb][name] = await call();
  }
}
out.sent = sent.slice(0, 1);
out.port = {
  frozen: Object.isFrozen(api.equipmentWrites),
  keys: Object.keys(api.equipmentWrites).sort(),
  same: api.equipmentWrites.bind === api.bind && api.equipmentWrites.unbind === api.unbind
    && api.equipmentWrites.unbindAll === api.unbindSequence && api.equipmentWrites.retire === api.retireNode,
};

// --- Disconnect every Frame: one fenced unbind per Frame, in order; a conflict is skipped and never
// resent, an unknown stops the rest.
const queue = [answer(200), answer(409, "binding_generation_conflict"), thrown, answer(200)];
reply = () => queue.shift()();
const before = sent.length;
out.sequence = await api.equipmentWrites.unbindAll([
  { frameId: "f-1", generation: 1 }, { frameId: "f-2", generation: 2 },
  { frameId: "f-3", generation: 3 }, { frameId: "f-4", generation: 4 }]);
out.sequenceSent = sent.slice(before).map((entry) => [entry.url, entry.body.expected_generation]);
console.log(JSON.stringify(out));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "equipmentApi.js").as_uri(),
         (SRC / "domain/equipment.ts").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_an_answer_folds_into_the_dialogs_outcome_and_only_a_refusal_stays_open():
    assert _run()["outcome"] == [
        None,
        "Refused words.",
        {"ended": "Already done."},
        {"ended": "Changed words."},
        {"ended": "Unknown words."},
    ]


def test_a_done_answer_carries_no_words_and_every_other_carries_its_verbs_words():
    answers = _run()["answers"]
    for verb, by_reply in answers.items():
        assert by_reply["ok"] == {"outcome": "done"}, verb
        for name, answer in by_reply.items():
            if name == "ok":
                continue
            assert answer["outcome"] in {"already", "changed", "refused", "unknown"}, (verb, name)
            assert isinstance(answer["message"], str) and answer["message"].strip(), (verb, name)


UNKNOWN = "Central did not answer. Check this after the next refresh."
CHANGED = "Changed since you opened this. Reopen to review."


def test_each_verb_words_its_own_answers():
    answers = _run()["answers"]
    bind, unbind = answers["bind"], answers["unbind"]
    # Bind keeps its own conflict words; unbind's conflict is the dialogs' one wording.
    assert bind["conflict"] == {"outcome": "changed", "code": "binding_generation_conflict",
                                "message": "This Frame changed — reload and review its binding."}
    assert unbind["conflict"] == {"outcome": "changed", "code": "binding_generation_conflict",
                                  "message": CHANGED}
    assert bind["taken"]["message"] == "That output was just bound elsewhere. Choose another."
    # Unbind's 404s are "already"; every verb's unknown is Central's silence or a 5xx.
    for name in ("notBound", "unknownFrame"):
        assert unbind[name]["outcome"] == "already"
        assert unbind[name]["message"] == "Already done."
    for verb in ("bind", "unbind", "retire"):
        assert answers[verb]["gateway"] == {"outcome": "unknown", "code": None, "message": UNKNOWN}
        assert answers[verb]["thrown"] == {"outcome": "unknown", "code": None, "message": UNKNOWN}
    assert answers["retire"]["bound"] == {"outcome": "refused", "code": "node_bound",
                                          "message": "This Node still feeds a Frame. Disconnect every Frame first."}


def test_the_write_port_is_the_one_implementation_and_sends_the_captured_generation():
    out = _run()
    assert out["port"] == {"frozen": True, "keys": ["bind", "name", "retire", "unbind", "unbindAll"],
                           "same": True}
    assert out["sent"] == [{"url": "/v1/operator/frames/f-1/binding", "method": "PUT",
                            "body": {"device_id": "device-1", "output_id": "HDMI-A-1", "expected_generation": 4}}]


def test_nothing_in_the_console_offers_identify():
    """The owner, 2026-12-11: "2. Remove". The verb "identify" in a sentence is no offer."""
    offer = re.compile(r"Identify(?!\w)|/identify\b|identifyO|identify_|onIdentify")
    offenders = [f"{module.relative_to(SRC)}:{number}: {line.strip()}"
                 for module in sorted(SRC.rglob("*"))
                 if module.suffix in {".ts", ".tsx", ".js", ".jsx", ".css"} and "generated" not in module.parts
                 for number, line in enumerate(module.read_text().splitlines(), 1) if offer.search(line)]
    assert offenders == []


def test_the_frame_pages_disconnect_is_the_one_confirm_not_confirm_action():
    confirm = (SRC / "ConfirmAction.jsx").read_text()
    assert not re.search(r"export function unbindRequest\b", confirm)
    facet = (SRC / "BindingFacet.jsx").read_text()
    # Every import, a bare side-effect one (`import "./ConfirmAction.jsx";`) included.
    imports = re.findall(r'(?:from|import)\s+"([^"]+)"', facet)
    assert "./ConfirmAction.jsx" not in imports
    assert "./useMutate.js" not in imports
    assert "./domain/hdmi-port.tsx" in imports


def test_disconnect_every_frame_never_resends_a_conflict_and_stops_at_an_unknown():
    # S3 criterion 4's write half: each Frame once, in order, with its captured generation; the
    # conflict is not sent again, and after the unknown the fourth Frame is not attempted.
    out = _run()
    assert out["sequence"] == [
        {"frameId": "f-1", "outcome": "done", "label": "disconnected"},
        {"frameId": "f-2", "outcome": "changed", "label": "changed since you opened this"},
        {"frameId": "f-3", "outcome": "unknown", "label": "outcome unknown"},
        {"frameId": "f-4", "outcome": "not-attempted", "label": "not attempted"},
    ]
    assert out["sequenceSent"] == [["/v1/operator/frames/f-1/binding", 1], ["/v1/operator/frames/f-2/binding", 2],
                                   ["/v1/operator/frames/f-3/binding", 3]]
