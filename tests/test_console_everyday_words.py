"""Who acted, and a refused Show again, in the console's words (central/console/src/domain/everyday-words.ts,
domain/frame-status.ts `overrideView`), bundled by the console's own esbuild and run under Node (they are pure).

Who acted is the person's name Central serves beside the actor (`by_name`, the name their identity provider
last stated), "someone" for a person Central knows no name for, never the raw `person:<id>`. Show again's
refusal on the Never show list says "Not changed: …", never another action's "Not skipped: …".

Mutation probes: drop the name branch in `actorWords` -> the name cases fail; say a person as `by` -> the
"someone" case fails; give Show again skip's words in `NOT_DONE` -> the Show again case fails.
"""

import json
import subprocess

import pytest
from test_console_flow import _require_node
from test_console_routes_r4 import ESBUILD, SRC, _require_esbuild

PERSON = "person:op_abcdefghijklmnop"

SCRIPT = """
const pause = { kind: "pause", id: "p1", frame_ids: ["window"], by: PERSON, by_name: "Matt", started_at: 0, until: null };
const nameless = { ...pause, by_name: null };
process.stdout.write(JSON.stringify({
  named: actorWords(PERSON, "Matt"),
  nameless: actorWords(PERSON, null),
  script: actorWords("client:op_abcdefghijklmnop"),
  console: actorWords("console", null),
  pauseTitle: overrideView(pause, {}, null).title,
  namelessTitle: overrideView(nameless, {}, null).title,
  showAgainBusy: refusalWords("lock_busy", { action: "show-again", frame: "Photo from 3 Mar 2025" }),
  showAgainSilent: refusalWords("network", { action: "show-again", frame: "Photo from 3 Mar 2025" }),
}));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory):
    _require_node()
    _require_esbuild()
    folder = tmp_path_factory.mktemp("everyday-words")
    entry = folder / "entry.ts"
    entry.write_text("\n".join([
        f'import {{ actorWords, refusalWords }} from {json.dumps(str(SRC / "domain/everyday-words.ts"))};',
        f'import {{ overrideView }} from {json.dumps(str(SRC / "domain/frame-status.ts"))};',
        f"const PERSON = {json.dumps(PERSON)};",
        SCRIPT]) + "\n")
    bundle = folder / "entry.mjs"
    subprocess.run([str(ESBUILD), str(entry), "--bundle", "--format=esm", "--platform=node", f"--outfile={bundle}",
                    "--log-level=error"], check=True, timeout=60)
    result = subprocess.run(["node", str(bundle)], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(result.stdout)


def test_who_acted_is_the_persons_name(said):
    assert said["named"] == "Matt"
    assert said["pauseTitle"].startswith("Paused — by Matt")


def test_a_person_without_a_name_is_someone_never_their_id(said):
    assert said["nameless"] == "someone"
    assert said["namelessTitle"].startswith("Paused — by someone")
    assert "op_" not in said["namelessTitle"]
    assert (said["script"], said["console"]) == ("a script", "the console")


def test_show_again_refused_says_not_changed(said):
    assert said["showAgainBusy"] == "Not changed: Central is busy. Try again."
    assert said["showAgainSilent"] == "Not changed: Central did not answer. Try again."
