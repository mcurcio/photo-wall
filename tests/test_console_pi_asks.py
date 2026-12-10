"""The console's one store of what was asked of the Pis (domain/pi-asks.ts), run under Node as
tests/test_console_reboot.py runs domain/reboot.ts: a reboot whose confirm was pressed outlives the
page that asked it while its answer is on its way. Without Node it skips on a developer machine, but
FAILS where the checks are meant to run in full.
"""

import json
import subprocess
from pathlib import Path

from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const { piAsks } = await import(process.argv[1]);
const out = {};
const ask = (deviceId) => ({ kind: "reboot-pi", deviceId, playerId: null, pi: `Pi ${deviceId}`, frameIds: [],
  frameNames: [] });
const of = (deviceId) => piAsks.get().find((each) => each.deviceId === deviceId);

// A dialog left open: dropped when its page goes.
piAsks.begin(ask("open"));
// Confirmed, the answer on its way when the page goes; then Central takes it.
piAsks.begin(ask("taken"));
const taken = of("taken").requestId;
piAsks.sending(taken);
// Confirmed, the answer on its way when the page goes; then Central refuses it.
piAsks.begin(ask("refused"));
const refused = of("refused").requestId;
piAsks.sending(refused);
piAsks.dropUnsent();
out.afterLeaving = piAsks.get().map((each) => each.deviceId);
piAsks.sent(taken, true);
piAsks.update(taken, { phase: "waiting", requestId: "c-earlier" });
piAsks.sent(refused, false);
out.afterAnswers = piAsks.get().map((each) => [each.deviceId, each.phase, each.requestId]);
console.log(JSON.stringify(out));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "domain/pi-asks.ts").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_a_reboot_on_its_way_outlives_its_page_and_ends_as_central_answers():
    """Mutation probe: make `dropUnsent` drop every `confirming` ask again -> the taken reboot is
    gone after leaving, fails."""
    out = _run()
    assert out["afterLeaving"] == ["taken", "refused"]
    # Taken: it stays, following the command Central took; refused after its page went: forgotten.
    assert out["afterAnswers"] == [["taken", "waiting", "c-earlier"]]
