"""The live map's pure rules in the console (decision 0039; roadmap 3b-ii), bundled by the console's own esbuild
and run under Node.

- Which picture a Frame gets (central/console/src/domain/presented-picture.tsx `presentedState`): a Frame in setup
  none, Can't tell the dashed unknown shape whatever was served (only whether the Frame is available, never a
  last-known photo), a served presented photo that photo, any other word the solid "nothing" shape.
- The console's one address of a photo's picture (domain/thumbnail.ts `thumbnailHref`): Central's own path, the id
  encoded, never another origin.
- Never show names the photo the person sees (departure 4): the presented photo while Home serves one, else the
  plan's (`press` through domain/frame-asks.ts, the command it sends).

Mutation probes: map Can't tell to "nothing" -> the table fails; build the address from another path -> the
address test fails; send `photo.asset_id` always -> the Never show test fails.
"""

import json
import subprocess

import pytest
from test_console_flow import _require_node
from test_console_routes_r4 import ESBUILD, SRC, _require_esbuild

SCRIPT = """
const status = (word, setup = null) => ({ frame_id: "hall", word, setup, since: 0, because: { row: "showing" } });
const presenting = { assignment_id: "a-hall-1", asset_id: "asset-seen", since: 10, window: [0, 0.1, 1, 0.9], aspect: 1.5 };
const words = ["showing", "needs-a-look", "resting", "not-showing", "getting-ready", "cant-tell"];
const table = {};
for (const word of words) {
  table[word] = { served: presentedState(status(word), presenting), none: presentedState(status(word), null) };
}
table.setup = { served: presentedState(status(null, "needs-a-pi"), presenting), none: presentedState(status(null, "needs-a-pi"), undefined) };

const sent = [];
const commands = {
  neverShow: async (assetId) => { sent.push(assetId); return { ok: true, added: { entry: { entry_id: assetId }, skipped_on: [] } }; },
};
const place = (frameId, over) => ({ frame_id: frameId, name: frameId, x_mm: 0, y_mm: 0, size_mm: null,
  status: status("showing"), can: ["never-show"], ...over });
const plan = { assignment_id: "a-2", asset_id: "asset-planned", since: 12, secured: false, presented: false };
await press(place("seen", { photo: plan, presenting }), "never-show", commands, { pauseSeconds: 3600 });
await press(place("planned", { photo: plan, presenting: null }), "never-show", commands, { pauseSeconds: 3600 });

process.stdout.write(JSON.stringify({
  table,
  href: thumbnailHref("immich:3f2a/rev 2"),
  plain: thumbnailHref("asset-a"),
  sent,
}));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory):
    _require_node()
    _require_esbuild()
    folder = tmp_path_factory.mktemp("live-map")
    entry = folder / "entry.ts"
    entry.write_text("\n".join([
        f'import {{ presentedState }} from {json.dumps(str(SRC / "domain/presented-picture.tsx"))};',
        f'import {{ thumbnailHref }} from {json.dumps(str(SRC / "domain/thumbnail.ts"))};',
        f'import {{ press }} from {json.dumps(str(SRC / "domain/frame-asks.ts"))};',
        SCRIPT]) + "\n")
    bundle = folder / "entry.mjs"
    subprocess.run([str(ESBUILD), str(entry), "--bundle", "--format=esm", "--platform=node", f"--outfile={bundle}",
                    "--log-level=error"], check=True, timeout=60)
    result = subprocess.run(["node", str(bundle)], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(result.stdout)


def test_presented_state_table(said):
    assert said["table"] == {
        "showing": {"served": "presenting", "none": "nothing"},
        "needs-a-look": {"served": "presenting", "none": "nothing"},
        "resting": {"served": "presenting", "none": "nothing"},
        "not-showing": {"served": "presenting", "none": "nothing"},
        "getting-ready": {"served": "presenting", "none": "nothing"},
        # Can't tell: the dashed shape, never a photo, whatever was served.
        "cant-tell": {"served": "unknown", "none": "unknown"},
        # Setup: no picture region at all.
        "setup": {"served": "setup", "none": "setup"},
    }


def test_thumbnail_href_is_centrals_path(said):
    assert said["plain"] == "/v1/operator/library/thumbnails/asset-a"
    assert said["href"] == "/v1/operator/library/thumbnails/immich%3A3f2a%2Frev%202"


def test_never_show_names_the_presented_photo(said):
    assert said["sent"] == ["asset-seen", "asset-planned"]
