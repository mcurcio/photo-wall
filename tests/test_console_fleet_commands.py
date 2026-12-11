"""The fleet commands' pure parts (console DDD §10-§11, beads B2 and R0): fleetCommands.js
(`rebootTarget`, `rebootOffer`, `rebootRequest`, `sendReboot`, `rebootResult`, `askReboot`; the
reboot over the bus, decision 0038), run under Node as tests/test_console_players.py runs the
B1 model. A reboot in words is domain/reboot.ts's (tests/test_console_reboot.py). Without
Node it skips on a developer machine, but FAILS where the checks are meant to run in full. The
browser half is tests/browser/test_player_page_browser.py and tests/browser/test_pi_asks_browser.py.
"""

import json
import re
import subprocess
from pathlib import Path

from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const commands = await import(process.argv[1]);
const out = {};

// --- rebootTarget: an active device read.
const host = () => ({ received_at: 990 });
const read = (line, extra = {}) => ({ read_at: 1000, device_generation: 3, host: line,
  reboot: null, boot_claims: [], ...extra });
const node = (r, extra = {}) => ({ read: r, readAt: r?.read_at ?? null, error: null, ...extra });
const target = (n) => commands.rebootTarget(n);
out.target = [
  target(node(read(host()))),
  target(node(read(null))),
  target(node(read(host(), { device_generation: null }))),
  target(node(read(host()), { error: { code: "500", status: 500 } })),
  target({ read: null, readAt: null, error: { code: "node_device_unavailable", status: 403 } }),
];

// --- rebootRequest: the whole body frozen at the first press; no new command id while one is outstanding.
// The Node's newest reboot as Central serves it: asked and not answered yet, or (`outstanding` false) accepted.
const listed = (id, outstanding, extra = {}) => ({ request_id: id, reason: "console/2026-10-02", by: "console", version: null,
  state: "in_progress", failure: null, steps: [{ step: "asked", at: 990 }, { step: "accepted", at: outstanding ? null : 995 },
    { step: "online_again", at: null }], ...extra });
const bound = target(node(read(host())));
const built = commands.rebootRequest(bound, null, 1759363200, { commandId: "c-new", reason: "stuck" });
out.request = built;
out.frozen = Object.isFrozen(built) && Object.isFrozen(built.body);
out.whileOutstanding = commands.rebootRequest(bound, listed("c-1", true), 1000, { commandId: "c-new" });
out.badReason = commands.rebootRequest(bound, null, 1000, { commandId: "c-new", reason: "two words" });

// --- rebootOffer: the Node's newest reboot, judged by how Central says it stands.
const sent = commands.rebootRequest(bound, null, 1000, { commandId: "c-1" });
const offer = (newest, at, held = sent) => commands.rebootOffer(bound, newest, at, held).offer;
const result = (outcome, retryable = false) => ({ outcome, retryable, message: "" });
out.held = ["done", "already", "refused", "changed"].map((outcome) => commands.heldReboot(sent, result(outcome)) !== null)
  .concat([commands.heldReboot(sent, result("unknown", true)) !== null,
           commands.heldReboot(sent, result("unknown", false)) !== null]);
out.offers = {
  // A read that predates the send: the held request is not listed yet, so it still counts.
  staleReadNone: offer(null, 1002),
  staleReadOlderSettled: offer(listed("c-0", false), 1002),
  listedOutstanding: offer(listed("c-1", true), 1010),
  listedSettled: offer(listed("c-1", false), 1010),
  // Another outstanding request blocks: no retry of the held one, no new id.
  otherOutstanding: offer(listed("c-other", true), 1005),
  // Past Central's limit its own refusal decides; a person may ask again.
  otherLate: offer(listed("c-other", true, { state: "late" }), 1700, null),
  otherFailed: offer(listed("c-other", true, { state: "failed", failure: "not_delivered" }), 1010, null),
  // The held request is not listed and its retry window has ended: a new request.
  unlistedAfterWindow: offer(null, 1030),
  noHeld: offer(null, 1002, null),
};
out.newWhileHeld = commands.rebootRequest(bound, null, 1002, { commandId: "c-2", held: sent });

// --- sendReboot: the ONE send path; judged on node.latest() at call time, refuses without a POST.
const posts = [];
globalThis.fetch = async (url, init) => {
  posts.push({ url, body: JSON.parse(init.body) });
  return new Response(JSON.stringify({ duplicate: false }), { status: 200 });
};
const frozenAt1000 = commands.rebootRequest(bound, null, 1000, { commandId: "c-a" });
const hook = (r) => ({ latest: () => node(r) });
const send = async (request, r) => {
  const before = posts.length;
  const outcome = await commands.sendReboot("d-1", request, hook(r));
  return { outcome: outcome.outcome, message: outcome.message, posts: posts.length - before };
};
out.send = {
  // The dialog was frozen at read 1000; the newest read, at 1005, lists another tab's queued request.
  staleDialog: await send(frozenAt1000, read(host(), { read_at: 1005, reboot: listed("c-x", true) })),
  outOfDate: await send(frozenAt1000, read(host(), { read_at: 1031 })),
  inWindow: await send(frozenAt1000, read(host(), { read_at: 1005 })),
  // A held retry the read lists as outstanding re-sends the identical body.
  heldRetry: await send(frozenAt1000, read(host(), { read_at: 1040, reboot: listed("c-a", true) })),
  // The device is no longer readable after the dialog opened: the frozen request is out of date.
  deviceGone: await send(frozenAt1000, read(host(), { read_at: 1005, device_generation: null })),
};
out.sentBodies = posts.map((post) => post.body);
out.sentUrl = posts[0]?.url;
out.frozenBody = frozenAt1000.body;

// --- sendReboot's per-device in-flight guard: a second call while a POST for that device is in flight sends nothing.
const gated = [];
let pending = [];
globalThis.fetch = async (url) => {
  gated.push(url);
  return new Promise((resolve, reject) => pending.push({ resolve, reject }));
};
const ok = () => new Response(JSON.stringify({ duplicate: false }), { status: 200 });
// Answer every POST in flight (each with `how`), then let the sends settle.
const answerAll = (how) => { const now = pending; pending = []; now.forEach(how); };
const resolveOk = ({ resolve }) => resolve(ok());
const flight = (device = "d-1") => commands.sendReboot(device, frozenAt1000, hook(read(host(), { read_at: 1005 })));
const words = (r) => ({ outcome: r.outcome, message: r.message });
const first = flight();
const secondCall = flight();
const otherDevice = flight("d-2");
const postsWhileInFlight = gated.length;
answerAll(resolveOk);
out.guard = { second: words(await secondCall), postsWhileInFlight, first: words(await first),
  otherDevice: (await otherDevice).outcome };
// Released after a failed request (the abort budget's rejection), and after an answer.
const afterFirst = flight();
answerAll(({ reject }) => reject(new DOMException("timed out", "TimeoutError")));
out.guard.afterAnswer = (await afterFirst).outcome;
const afterFailure = flight();
answerAll(resolveOk);
out.guard.afterFailure = (await afterFailure).outcome;
out.guard.posts = gated.length;

// --- askReboot: Home's and the Pi page's one way to ask; a lost answer re-sends the body frozen at
// the first press, and any other outcome forgets it.
const asked = [];
const answers = [];
globalThis.fetch = async (url, init) => {
  asked.push(JSON.parse(init.body));
  const next = answers.shift();
  return next === "lost" ? new Response("", { status: 502 })
    : new Response(JSON.stringify({ duplicate: next === "duplicate" }), { status: 200 });
};
const latestHook = (r) => ({ latest: () => node(r) });
const askOnce = async (requestId, r, answer) => {
  if (answer !== undefined) answers.push(answer);
  const before = asked.length;
  const reply = await commands.askReboot({ deviceId: "d-ask", requestId, node: latestHook(r) });
  return { reply, posts: asked.length - before };
};
out.ask = {
  // The Pi's node read has not arrived: nothing is asked.
  unread: await askOnce("c-ask", null),
  // The first press's answer is lost; its outcome is unknown.
  lost: await askOnce("c-ask", read(host(), { read_at: 1000 }), "lost"),
  // Pressed again: the newest read shows it outstanding; the frozen body is re-sent
  // and Central answers "already".
  again: await askOnce("c-ask", read(host(), { read_at: 1005,
    reboot: listed("c-ask", true) }), "duplicate"),
  // Taken, so forgotten: the same id pressed again is a new request, judged on the newest read.
  forgotten: await askOnce("c-ask", read(host(), { read_at: 1010,
    reboot: listed("c-ask", true) })),
  done: await askOnce("c-done", read(host(), { read_at: 1000 }), "new"),
};
out.askBodies = asked;

// --- A lost press, its dialog cancelled, then a new press (a new ask, a new id): the lost press's
// body is re-sent, never a second request; once its window ends unlisted, a new press is new.
const crossed = [];
const crossAsk = async (requestId, r, answer) => {
  if (answer !== undefined) answers.push(answer);
  const before = asked.length;
  const reply = await commands.askReboot({ deviceId: "d-cross", requestId, node: latestHook(r) });
  crossed.push(...asked.slice(before).map((body) => body.command_id));
  return { reply, posts: asked.length - before };
};
out.cross = {
  lost: await crossAsk("c-first", read(host(), { read_at: 1000 }), "lost"),
  // The read does not list it yet and its window is open: the first press's body goes again.
  newPress: await crossAsk("c-second", read(host(), { read_at: 1005 }), "duplicate"),
  // Lost once more, then pressed after its window with no read listing it: a fresh request.
  lostAgain: await crossAsk("c-third", read(host(), { read_at: 1010 }), "lost"),
  afterWindow: await crossAsk("c-fourth", read(host(), { read_at: 1041 }), "new"),
};
out.crossed = crossed;

// --- rebootResult: Central's answer in the equipment outcome vocabulary.
const answer = (ok, status, error = null, data = null) => commands.rebootResult({ ok, status, error, data });
out.results = [
  answer(true, 200, null, { duplicate: false }),
  answer(true, 200, null, { duplicate: true }),
  answer(false, 502),
  answer(false, 403, "node_device_unavailable"),
  answer(false, 422, "invalid_operator_reboot"),
  answer(false, 409, "node_reboot_outstanding"),
  answer(false, 409, "node_not_heard"),
  answer(false, 503, "node_reboot_unavailable"),
  answer(false, 418, "a_new_code"),
];
console.log(JSON.stringify(out));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "fleetCommands.js").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_reboot_needs_only_an_active_device_read_or_says_why_not():
    out = _run()
    assert out["target"] == [
        {"available": True, "deviceGeneration": 3},
        # No host value heard: the reboot goes over the Node's link all the same.
        {"available": True, "deviceGeneration": 3},
        {"available": False, "reason": "the device generation is not served"},
        {"available": False, "reason": "the last node read failed (500); press Refresh"},
        {"available": False, "reason": "no current node record for this box"},
    ]


def test_the_reboot_request_is_frozen_whole_at_its_first_press():
    out = _run()
    assert out["request"] == {
        "body": {"command_id": "c-new", "reason": "console/2025-10-02/stuck"},
        "retryUntil": 1759363230,
    }
    assert out["frozen"] is True


def test_no_new_command_id_while_a_request_is_outstanding():
    out = _run()
    assert out["whileOutstanding"] == {
        "refused": "a reboot request is queued; only the page that sent it can retry it"}
    assert out["badReason"] == {"refused": "a reason is one word: letters, digits and _ . : / - only"}


def test_the_newest_reboot_is_judged_by_how_central_says_it_stands():
    out = _run()
    # Held: recorded (done, already) or retryable unknown; not refused or changed.
    assert out["held"] == [True, True, False, False, True, False]
    assert out["offers"] == {
        "staleReadNone": "retry", "staleReadOlderSettled": "retry",
        "listedOutstanding": "retry", "listedSettled": "new",
        "otherOutstanding": "blocked", "otherLate": "new", "otherFailed": "new",
        "unlistedAfterWindow": "new", "noHeld": "new"}
    assert out["newWhileHeld"] == {"refused": (
        "the reboot request this page sent may still be queued; only that request can be retried")}


def test_send_reboot_judges_the_newest_read_at_call_time_and_refuses_without_a_post():
    send = _run()["send"]
    # The dialog frozen at read 1000 meets a read at 1005 listing another outstanding request.
    assert send["staleDialog"] == {"outcome": "changed", "posts": 0,
                                   "message": "Another reboot request for this Player is outstanding; close this dialog and review it."}
    assert send["outOfDate"] == {"outcome": "changed", "posts": 0,
                                 "message": "This request is out of date; close and reopen."}
    assert send["deviceGone"]["posts"] == 0
    assert send["inWindow"] == {"outcome": "done", "posts": 1,
                                "message": "Reboot recorded."}
    assert send["heldRetry"]["posts"] == 1


def test_send_reboot_holds_one_post_in_flight_per_device():
    """The guard lives in the one send path (R1): a second call for a device while its POST is in
    flight answers `changed` with no POST; another device is not held; the hold is released after an
    answer and after a failed request."""
    guard = _run()["guard"]
    assert guard["second"] == {"outcome": "changed", "message": "A reboot for this Player is already being sent."}
    assert guard["postsWhileInFlight"] == 2  # d-1 once, d-2 once; the second d-1 call sent nothing
    assert guard["first"]["outcome"] == "done" and guard["otherDevice"] == "done"
    assert guard["afterAnswer"] == "unknown" and guard["afterFailure"] == "done"
    assert guard["posts"] == 4


def test_a_held_retry_posts_the_identical_frozen_body():
    out = _run()
    assert out["sentBodies"] == [out["frozenBody"], out["frozenBody"]]
    assert out["sentUrl"] == "/v1/operator/node/devices/d-1/reboots"


def test_send_reboot_is_the_only_poster_of_reboots():
    # §10 guarantee strength: test-level. Every console source whose code names the reboots
    # route (a string or template literal ending in /reboots) is fleetCommands.js, once, inside
    # sendReboot, after its call-time check.
    route = re.compile(r"/reboots[`'\"]")
    naming = {module.name: module.read_text() for module in [*SRC.rglob("*.js"), *SRC.rglob("*.jsx")]
              if route.search(module.read_text())}
    assert list(naming) == ["fleetCommands.js"]
    source = naming["fleetCommands.js"]
    assert len(route.findall(source)) == 1
    start = source.index("export async function sendReboot(")
    at = route.search(source).start()
    assert start < at < source.index("\n}\n", start)
    assert "rebootRefusal(request, node.latest())" in source[start:at]


def test_ask_reboot_resends_a_lost_press_with_its_frozen_body_and_forgets_any_other_outcome():
    out = _run()
    ask = out["ask"]
    assert ask["unread"] == {"posts": 0, "reply": {
        "refused": "Still reading this Pi's state from Central. Try again in a moment."}}
    assert ask["lost"] == {"posts": 1, "reply": {"refused": "Central did not answer. Check this after the next refresh."}}
    # The identical body.
    assert ask["again"] == {"posts": 1, "reply": {"taken": True, "commandId": "c-ask"}}
    assert ask["forgotten"]["posts"] == 0
    # Another request outstanding is worded as Central's own 409 is.
    assert ask["forgotten"]["reply"] == {
        "refused": "Another reboot request for this Player is outstanding; close this dialog and review it."}
    assert ask["done"] == {"posts": 1, "reply": {"taken": True, "commandId": "c-done"}}
    bodies = out["askBodies"]
    assert bodies[0] == bodies[1] and bodies[0]["command_id"] == "c-ask"
    assert bodies[2]["command_id"] == "c-done"


def test_a_lost_press_is_resent_by_the_next_press_for_that_pi_never_a_second_request():
    """A press whose answer was lost, its dialog cancelled, then a new press (a new ask): the lost
    press's body is sent again and the answer names its command, so the new ask follows it. Mutation
    probe: key the held request by the ask's id again -> `newPress` posts `c-second`, fails."""
    out = _run()
    cross = out["cross"]
    assert cross["lost"]["reply"] == {"refused": "Central did not answer. Check this after the next refresh."}
    assert cross["newPress"] == {"posts": 1, "reply": {"taken": True, "commandId": "c-first"}}
    assert cross["afterWindow"] == {"posts": 1, "reply": {"taken": True, "commandId": "c-fourth"}}
    assert out["crossed"] == ["c-first", "c-first", "c-third", "c-fourth"]


def test_reboots_are_sent_only_through_send_reboot():
    # The only caller of `sendReboot` outside fleetCommands.js is the Update the wall journey; Home
    # and a Node's page ask through `askReboot` (fleetCommands.js), handed to them by their routes:
    # homeCommands.js re-exposes it and sends nothing itself; no page or domain module sends one.
    call = re.compile(r"\bsendReboot\(")
    modules = [*SRC.rglob("*.js"), *SRC.rglob("*.jsx"), *SRC.rglob("*.ts"), *SRC.rglob("*.tsx")]
    callers = sorted(module.name for module in modules
                     if module.name != "fleetCommands.js" and call.search(module.read_text()))
    assert callers == ["UpdateWallPage.jsx"]
    home = (SRC / "homeCommands.js").read_text()
    assert re.search(r'import \{ askReboot \} from "\./fleetCommands\.js";', home)
    assert "sendReboot" not in home and "rebootRequest" not in home
    for page in ("pages/node-page.tsx", "domain/node-layer.tsx", "domain/pi-actions.tsx"):
        source = (SRC / page).read_text()
        assert not re.search(r'from "[./]*/fleetCommands\.js"', source), page
        assert not call.search(source), page
    assert "askReboot={askReboot}" in (SRC / "fleetRoutes.jsx").read_text()


def test_reboot_answers_use_the_equipment_outcomes():
    results = _run()["results"]
    assert [(entry["outcome"], entry["retryable"]) for entry in results] == [
        ("done", False), ("already", False), ("unknown", True),
        ("changed", False), ("refused", False), ("changed", False), ("changed", False), ("refused", False), ("refused", False)]
    assert results[1]["message"] == "Already recorded."
    assert results[4]["message"] == "Central could not read the request."
    assert results[5]["message"] == (
        "Another reboot request for this Player is outstanding; close this dialog and review it.")
    # A Node that states no start is offline or on an older release (acceptance 8's 409).
    assert results[6]["message"] == ("Central has not heard which start this Node is on, so it cannot be asked: it is "
                                     "offline, or its release is older and needs an Install first.")
    assert results[7]["message"] == "Central cannot send requests to Nodes right now."
    assert results[8]["message"] == "Refused: a new code."


def test_no_reboot_is_linked_to_a_later_boot_by_timestamps():
    # §10: a later boot does not show what caused it; the old "subsequent boot" correlation is gone.
    offenders = [module.name for module in [*SRC.rglob("*.js"), *SRC.rglob("*.jsx")]
                 if "subsequent boot" in module.read_text().lower()]
    assert offenders == []
