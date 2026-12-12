"""What a Frame view may say (owner, 2026-12-11, N3 = A, guidance): Home, the Wall, Show now, Now and a Frame's
page say whether the Frame is available and where its cause is. They never name a Node "Pi" or the Player "photo
app", and never offer to restart or reboot anything: the layer's own page does.

Every string literal and JSX text of the modules those pages import, found by walking the imports from the page
modules, so a new file is held without being listed. Comments, code names, types and import paths are not words.
The same rule over the rendered text is tests/browser/test_frame_view_words_browser.py.

Mutation probe: put "photo app" in one string of domain/frame-power.tsx: it fails here.
"""
import json
import re
import subprocess
from pathlib import Path

from test_console_flow import _require_node

CONSOLE = Path(__file__).parents[1] / "central/console"
# The pages that are about Frames: Home, the Wall with the Frame's page and Edit layout, Now and Show now.
PAGES = ("pages/home-page.tsx", "WallPage.jsx", "RunsRegion.jsx", "ShowNowFlow.jsx", "FrameHealthBadges.jsx",
         "MediaPipeline.jsx")

FORBIDDEN = re.compile(r"\bPis?\b|\bphoto app\b|\breboot|\bRestart\b|\brestart (?:the|it|this|its)\b", re.IGNORECASE)
# What a person reads that holds a forbidden word and is no action on a Node, each with its reason.
ALLOWED = {
    "Restart it": "Show now's answer for a Scene that is already showing: it starts the Scene again, no Node",
}
# A layer's own words, which a Frame view imports for one of them.
LAYER_WORDS = {
    "domain/node-words.ts": "the Node's words, said on the Node's page; port-choice.ts takes its reach word alone",
}
# A value of the code, never drawn: one lower-case word, or one with dashes, dots or slashes.
CODE = re.compile(r"[a-z0-9_./:#-]+")

SCRIPT = r"""
const ts = (await import(process.argv[1])).default;
const fs = await import("node:fs");
const path = await import("node:path");
const root = process.argv[2];
const found = {};
const open = JSON.parse(process.argv[3]).map((name) => path.join(root, name));
const resolve = (from, name) => {
  const base = path.resolve(path.dirname(from), name);
  return [base, `${base}.ts`, `${base}.tsx`, `${base}.js`, `${base}.jsx`].find((each) => fs.existsSync(each) && fs.statSync(each).isFile());
};
const strings = (value) => typeof value === "string" ? [value] : value !== null && typeof value === "object" ? Object.values(value).flatMap(strings) : [];
while (open.length > 0) {
  const file = open.pop();
  const name = path.relative(root, file);
  if (name in found || name.startsWith("generated")) continue;
  const text = fs.readFileSync(file, "utf8");
  if (file.endsWith(".json")) { found[name] = strings(JSON.parse(text)); continue; }
  if (!/\.(tsx?|jsx?)$/.test(file)) continue;
  const words = found[name] = [];
  const visit = (node) => {
    if (ts.isImportDeclaration(node) || (ts.isExportDeclaration(node) && node.moduleSpecifier)) {
      if (node.importClause?.isTypeOnly !== true) {
        const to = resolve(file, node.moduleSpecifier.text);
        if (node.moduleSpecifier.text.startsWith(".")) { if (to === undefined) throw new Error(`${name}: ${node.moduleSpecifier.text}`); open.push(to); }
      }
      return;
    }
    if (ts.isTypeNode(node) || ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)) return;
    if (ts.isStringLiteralLike(node) || ts.isJsxText(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) {
      const said = node.text.replace(/&apos;/g, "'").replace(/\s+/g, " ").trim();
      if (said !== "") words.push(said);
    }
    ts.forEachChild(node, visit);
  };
  visit(ts.createSourceFile(file, text, ts.ScriptTarget.Latest, false, /x$/.test(file) ? ts.ScriptKind.TSX : ts.ScriptKind.TS));
}
console.log(JSON.stringify(found));
"""


def frame_view_strings() -> dict[str, list[str]]:
    _require_node()
    library = CONSOLE / "node_modules/typescript/lib/typescript.js"
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", library.as_uri(), str(CONSOLE / "src"), json.dumps(PAGES)],
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_no_frame_view_names_the_hardware_as_a_pi_or_offers_to_restart_it():
    strings = frame_view_strings()
    # The walk reaches what each page draws, or it proves nothing.
    assert {"domain/frame-status.ts", "domain/frame-power.tsx", "domain/find-the-cause.tsx", "pages/frame-page.tsx",
            "Plan.jsx", "BindingFacet.jsx", "Guidance.jsx", "powerWords.json"} <= set(strings)
    assert set(LAYER_WORDS) <= set(strings)
    said = {(module, words) for module, found in strings.items() for words in found}
    wrong = sorted((module, words) for module, words in said
                   if module not in LAYER_WORDS and FORBIDDEN.search(words) and not CODE.fullmatch(words) and words not in ALLOWED)
    assert wrong == []
    assert set(ALLOWED) <= {words for _, words in said}      # an allowance nothing says any more goes


def test_a_frames_power_tab_with_no_display_seen_names_no_layer():
    """A setting tab names no layer (UX.md section 2): the Frame waits for a display, not for the Node."""
    power = frame_view_strings()["domain/frame-power.tsx"]
    assert "No display has been seen for this Frame yet. Its power settings appear once one is." in power
    assert not [words for words in power if "display" in words and re.search(r"\bNode\b", words)]
