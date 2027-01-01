"""The console's routes (flow design §6, bead 1b): R4 by import reachability, the route
tables' sample paths, and the hash routes' round trip.

R4: Display controls are reachable only from the Wall side. The shell mounts Show sections
always (hidden when not current) and Wall sections only while current, so R4 holds as long as
nothing the Show, fleet and neutral route tables import can reach a module only the Wall needs
(the WALL-ONLY CLOSURE: everything `wallRoutes.jsx` reaches but the shell's own modules and the
modules declared shared with the other sides, `SHARED_WITH_SHOW`), no Show, fleet or neutral
module names the display's calibration route, and the shell's own modules reach the Wall's only
through `wallRoutes.jsx`. The browser half (tests/browser/test_console_shell_browser.py)
visits every sample path.

G1 (console DDD §49) by the same graph: the worklists (Needs attention, the Wall's To finish
list), a Node's own words and Find the cause import models, never a page
module (a route table, the shell or a `*Page.jsx`) and never a write module (`WRITE_MODULES`),
followed transitively. A worklist only links; the write lives in the home it links to.

THE MODULE GRAPH is the bundler's: esbuild (shipped with Vite in the console's
node_modules) bundles the entry points with a metafile, whose `inputs` list every module and
what each one imports. It is cross-checked against an import scan of each module, and any
disagreement is an error, so neither can miss an import silently: a lexer tricked by JSX text
(`</p>`, an apostrophe, `http://`, `/*`) disagrees with the bundler, and a bundler resolving
something unexpected disagrees with the scan. Without Node or esbuild the tests skip on a
developer machine but FAIL where the checks must run (`CI` or `PHOTO_WALL_BROWSER_TESTS`).

The import scan itself FAILS CLOSED: it lexes each module (comments, strings, template and
regular expression literals), and every `import`/`export` it finds in code must be a form it
reads (`import … from "x"`, `import "x"`, `export … from "x"`, `import("x")`,
`` import(`x`) ``) naming a module it resolves to a file (relative, or root-relative "/src/…"
as Vite reads it) or a package; anything else (`import.meta.glob`, a computed `import()`) is
an error, not a skip. The self-tests below give both small synthetic sources.

S1 (console design system) by the same scan and bundler, over every module of the catalog
layers: imports point down only, `pages -> domain -> patterns -> ui -> design`, and the
design, primitive and pattern layers import no console module outside the layers (no
model: `facts`, `health`, `join`, `players`, `routes`). TypeScript's type-only
imports count too. The legacy modules at the top of src/ may import any layer.

The round trip runs routes.js itself under Node (a pure module, no React), which the console
build already requires.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_console_flow import _require_node

CONSOLE = Path(__file__).parents[1] / "central/console"
SRC = CONSOLE / "src"
ESBUILD = CONSOLE / "node_modules/.bin/esbuild"
SOURCE_SUFFIXES = (".js", ".jsx", ".ts", ".tsx")
SAMPLES = json.loads((SRC / "routeSamples.json").read_text())
TABLES = {"show": "showRoutes.jsx", "wall": "wallRoutes.jsx", "fleet": "fleetRoutes.jsx",
          "settings": "settingsRoutes.jsx", "neutral": "neutralRoutes.jsx"}
# The Frame page, its Position tab and the live adjustment that writes a Frame's calibration,
# and its Picture tab with the session and routes that write the display's picture (1c K1), and the
# picture and Position Histories, whose Restores are writes of those sessions (configuration
# snapshots K1, K2).
DISPLAY_CONTROLS = {"frame-page.tsx", "frame-position.tsx", "liveAdjustment.js", "frame-picture.tsx",
                    "pictureSession.js", "pictureApi.js", "picture-history.tsx", "position-history.tsx"}
# The display's calibration routes (central/fleet/node_routes.py
# `/v1/operator/frames/{frame_id}/calibration-…`): only the Wall side may name them. Matched with
# the interpolated Frame id's closing brace, so no hash route can be mistaken for one.
CALIBRATION_ROUTE = "}/calibration"
# Modules the Wall table reaches that the Show, fleet or neutral sides use too, besides the
# shell's own. The
# rest of the Wall's closure is Wall-only: sharing another module is a design decision, made
# here, and none of these may be a display control or name the calibration route.
SHARED_WITH_SHOW = {
    "ConfirmAction.jsx",  # every confirmation
    "PrecedenceExplanation.jsx",  # Central's Runs on a frame: Frame Overview and the Now page's Why
    "equipmentApi.js",  # the equipment reads and writes
    # An equipment write's answer and its fold into a dialog's outcome, pure.
    "equipment.ts",
    "given-name.ts",  # what a given name may be, and why one was refused: a Node's, a Frame's, a wall's
    "sendOutcome.js",  # the one outcome pattern: UNKNOWN_MESSAGE, CHANGED_MESSAGE, held requests
    "fact-line.tsx",  # the one fact renderer: the Binding facet's Panel at enrollment (§19)
    "framesApi.js",
    "projection.js",
    "routeSamples.json",  # every route table's sample paths
    "useMutate.js",  # refresh after a write
    # The Frames whose Node lacks a change, and why: Night off's week and Home, and the Picture tab's copy. Reads only.
    "unreached-nodes.tsx",
    # A Frame's queue (0067): photos are picked from a saved Source's pool, which the Show side edits; a photo's
    # length in words, which the Node's page picks too. Reads and words.
    "photo-length.ts",
    "source-choices.ts",
    "source-pool-view.tsx",
    "photoSourcesApi.js",
    "sourceWords.js",
    "sourceNames.js",  # a Source's plain name: the Show side's lists and the Frame page's Photos
    # The Fit board (follow-ups C1): one read of how a selection fits the Frames, hosted by the
    # Show side (Photo source editor, Sources, Scene editor, Show now), Settings › Photo fit and
    # the Frame page (its Photos, and its profile and Position as drafts). Reads only: the
    # analysis is a question in a body, the settings write is Settings' own.
    "photo-fit.ts",
    "photo-fit-board.tsx",
    "photoFitApi.js",
    "photo-sheet.tsx",  # the photo a Fit board's sample opens
    # A Frame's box on its screen as it hangs (frame box run fb-10): the Scene's Frame picker
    # draws a Frame no photo is judged for yet at its Position's shape, by the box's one home.
    # Pure numbers and words, no write.
    "position-box.ts",
    "placement.js",
    "turn-words.ts",
    "libraryApi.js",  # the photo sheet's one photo's facts
    # (The fleet host read's shape, domain/hosts-read.ts, is the shell's own too: its menu count and
    # Central's word are read from it, decision 0038.)
    # (A Frame's status in words, domain/frame-status.ts, is the shell's own since decision 0036:
    # its top bar says the house word.)
    # The Nodes' names and their pages' addresses. Words, no write.
    "players.js",
    "find-the-cause.tsx",  # the one link from a Frame to its cause: Home's rows and cards, the Frame's page
    # The everyday actions (decision 0036, As built: slice 3): one list of what may be pressed on a Frame, one store
    # of what was asked, one request-in-progress slot, the Never show toast and one port of the routes, for Home's
    # tiles and the Frame page's header alike. Each press is a wall action or Back to normal, never a display control;
    # the port reaches All off and All on through the week page's module, which the Frame page does not call.
    "frame-actions.ts",
    "frame-asks.ts",
    "frame-ask-slot.tsx",
    "never-show-list.tsx",
    "homeCommands.js",
    # What a Frame presents (decision 0039, the live map): one picture of it for Home's tiles and the Frame page's
    # header, and the console's one address of a photo's picture (also the Never show list's). Reads only.
    "presented-picture.tsx",
    "thumbnail.ts",
    "powerScheduleApi.js",
    # Display power's one copy home (Night off, holds, Resting, the power line): the week page and
    # the Frame page's Why, Power tab and status chip. Words only.
    "powerWords.js",
    "powerWords.json",
    # The house's lights: House › Lights and a Pi's Hardware page read and write them; a Frame's
    # Lighting tab reads them for its room light picker and what its Pi draws with, and says them
    # the same way (domain/room-lights/: its requests, its words and the drawn line). The paper
    # profiles: Settings › Paper profiles lists, adds and removes them; a Frame's Lighting tab reads
    # the list for its paper's profile (domain/paper-profiles/api.ts).
    "api.ts",
    "model.ts",
    "drawn-line.tsx",
    # The one answer a request folds to. (Central's generated types, contract.ts, are the shell's
    # own since sign-in: its sign-in card reads Central's answers through them, decision 0035.)
    "answer.ts",
    # (Power and the week's houseApi.js and weekApi.js are the shell's own: its house clock,
    # houseClock.js, reads Settings › House for every time the console shows.)
}
# The console's write modules: the operator write primitive and every module that wraps a
# write (framesApi writes, the delete confirmation, refresh-after-write, equipment writes).
# Every write path reaches `apiWrite.js`, so a closure that holds none of these holds no write.
WRITE_MODULES = {"apiWrite.js", "framesApi.js", "ConfirmAction.jsx", "useMutate.js",
                 "equipmentApi.js"}
# G1's list modules (console DDD §49): the Wall's To finish list and model, Central's
# statements of a Node's own health, Find the cause, and the one module that words a Frame's status. Needs
# attention's three (its page, its list and the strip) went when Home took their place (decision
# 0036); Home itself is a page, and its writes are its own.
G1_LIST_MODULES = ["domain/wall-frames.tsx", "unfinished.js", "domain/node-words.ts", "domain/port-choice.ts",
                   "domain/frame-status.ts", "domain/find-the-cause.tsx"]
# The shell's own page-level modules, besides the route tables and every `*Page.jsx`.
SHELL_PAGES = {"main.jsx", "App.jsx", "Shell.jsx"}
# sceneTargets.js is not listed: since S1 join.js reads a Run's origin from showState.js, which
# re-exports it, so the shell's own modules reach it.


class ScanError(Exception):
    """An import the scan cannot read or resolve: R4 cannot be shown, so the test fails."""


# A `/` starts a regular expression literal, not a division, after one of these characters
# or keywords (and at the start of the source).
_REGEX_AFTER_CHARS = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_AFTER_WORDS = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
                      "throw", "case", "do", "else", "yield", "await"}
_WORD = re.compile(r"[\w$]+$")


def _lex(text):
    """`text` with its comments blanked (offsets and newlines kept), and the (start, end)
    spans of its string, template and regular-expression literals.

    A quote left unterminated on its line is not a string (an apostrophe in JSX text), and a
    `/` whose literal would not close on its line is a plain character, as JavaScript
    allows neither literal to span lines.
    """
    code = list(text)
    spans = []
    n = len(text)

    def blank(start, end):
        for k in range(start, end):
            if code[k] != "\n":
                code[k] = " "

    def regex_may_start(i):
        before = "".join(code[:i]).rstrip()
        if not before:
            return True
        word = _WORD.search(before)
        if word is not None:
            return word.group() in _REGEX_AFTER_WORDS
        return before[-1] in _REGEX_AFTER_CHARS

    i = 0
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            end = text.find("\n", i)
            end = n if end < 0 else end
            blank(i, end)
            i = end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise ScanError(f"unterminated comment at offset {i}")
            blank(i, end + 2)
            i = end + 2
        elif c in "'\"":
            j = i + 1
            while j < n and text[j] not in (c, "\n"):
                j += 2 if text[j] == "\\" else 1
            if j < n and text[j] == c:
                spans.append((i, j + 1))
                i = j + 1
            else:
                i += 1
        elif c == "`":
            j, depth = i + 1, 0
            while j < n and not (text[j] == "`" and depth == 0):
                if text[j] == "\\":
                    j += 1
                elif text.startswith("${", j):
                    depth += 1
                    j += 1
                elif text[j] == "}" and depth > 0:
                    depth -= 1
                j += 1
            if j >= n:
                raise ScanError(f"unterminated template literal at offset {i}")
            spans.append((i, j + 1))
            i = j + 1
        elif c == "/" and regex_may_start(i):
            j, in_class = i + 1, False
            while j < n and text[j] != "\n" and (in_class or text[j] != "/"):
                if text[j] == "\\":
                    j += 1
                elif text[j] == "[":
                    in_class = True
                elif text[j] == "]":
                    in_class = False
                j += 1
            if j < n and text[j] == "/":
                spans.append((i, j + 1))
                i = j + 1
            else:
                i += 1
        else:
            i += 1
    return "".join(code), spans


_STR = r"""(?:"(?P<d>[^"\n]*)"|'(?P<s>[^'\n]*)'|`(?P<t>[^`$]*)`)"""
_IMPORT_FROM = re.compile(
    r"import\s*(?:[\w$]+\s*,?\s*)?(?:\*\s*as\s+[\w$]+\s*|\{[^}]*\}\s*)?from\s*" + _STR)
_IMPORT_BARE = re.compile(r"import\s*" + _STR)
_IMPORT_CALL = re.compile(r"import\s*\(\s*" + _STR + r"\s*\)")
_EXPORT_FROM = re.compile(r"export\s*(?:\*(?:\s*as\s+[\w$]+)?|\{[^}]*\})\s*from\s*" + _STR)
_EXPORT_LOCAL = re.compile(
    r"export\s+(?:default|const|let|var|function|class|async|type|interface|enum|abstract)\b"
    r"|export\s*\{[^}]*\}(?!\s*from\b)")
_KEYWORD = re.compile(r"\b(import|export)\b")
_PACKAGE = re.compile(r"(?:@[\w.-]+/)?[\w.-]+(?:/[\w./-]+)?")


def _type_only(statement):
    """Whether an import or re-export statement carries types alone (`import type …`, or
    every named binding marked `type`): TypeScript erases it, so the bundler never sees it."""
    if re.match(r"(?:import|export)\s+type\b(?!\s*(?:,|from\b))", statement):
        return True
    names = re.search(r"\{([^}]*)\}", statement)
    if names is None or re.match(r"import\s*[\w$]+\s*,", statement):
        return False
    bindings = [part.strip() for part in names.group(1).split(",") if part.strip()]
    return bool(bindings) and all(re.match(r"type\s", part) for part in bindings)


def _specifiers(text, name="<source>", *, values_only=False):
    """Every module specifier `text` imports or re-exports, statically or dynamically.
    With `values_only`, the type-only statements (`_type_only`) are left out.

    Raises ScanError for an `import`/`export` in code that is none of the forms read here.
    """
    code, spans = _lex(text)
    found = []
    for keyword in _KEYWORD.finditer(code):
        at = keyword.start()
        if any(start <= at < end for start, end in spans):
            continue  # a word inside a literal
        if code[:at].rstrip().endswith("."):
            continue  # a property, `x.import`
        line = code.count("\n", 0, at) + 1
        if keyword.group() == "import":
            if re.match(r"import\s*\.", code[at:]):
                raise ScanError(f"{name}:{line}: import.meta cannot be followed")
            if re.match(r"import\s*\(", code[at:]):
                match = _IMPORT_CALL.match(code, at)
            else:
                match = _IMPORT_FROM.match(code, at) or _IMPORT_BARE.match(code, at)
        else:
            match = _EXPORT_FROM.match(code, at)
            if match is None and _EXPORT_LOCAL.match(code, at):
                continue
        if match is None:
            raise ScanError(f"{name}:{line}: an {keyword.group()} the scan cannot read")
        if values_only and _type_only(match.group()):
            continue
        found.append(next(group for group in match.group("d", "s", "t") if group is not None))
    return found


def _imports(path, root=CONSOLE, *, values_only=False):
    """The console modules `path` imports, resolved to files; packages are left out. With
    `values_only`, the type-only imports are left out too (the bundler's view).

    Relative specifiers resolve against `path`, root-relative ones ("/src/…") against the
    Vite `root`, the catalog layers' alias ("@/…", tsconfig.json `paths`) against its `src/`,
    with Vite's extensions and index files. Anything unresolved is a ScanError.
    """
    resolved = set()
    for specifier in _specifiers(path.read_text(), path.name, values_only=values_only):
        if specifier.startswith(("./", "../")):
            base = (path.parent / specifier).resolve()
        elif specifier.startswith("@/"):
            base = (root / "src" / specifier[2:]).resolve()
        elif specifier.startswith("/"):
            base = (root / specifier.lstrip("/")).resolve()
        elif _PACKAGE.fullmatch(specifier) and not specifier.startswith("."):
            continue  # a package (react, react-dom/client)
        else:
            raise ScanError(f"{path.name}: cannot resolve {specifier!r}")
        candidates = [base, *(base.with_name(base.name + ext) for ext in SOURCE_SUFFIXES),
                      base.with_name(base.name + ".json"),
                      *(base / f"index{ext}" for ext in SOURCE_SUFFIXES)]
        found = next((candidate for candidate in candidates if candidate.is_file()), None)
        if found is None:
            raise ScanError(f"{path.name}: cannot resolve {specifier!r}")
        resolved.add(found)
    return resolved


def _require_esbuild():
    _require_node()
    if ESBUILD.is_file():
        return
    if os.environ.get("CI") or os.environ.get("PHOTO_WALL_BROWSER_TESTS"):
        pytest.fail("esbuild (the console build's) is absent where the console checks must run")
    pytest.skip("esbuild (the console build's) is absent: run `npm --prefix central/console ci`")


def bundler_graph(entries, root, workdir):
    """The bundler's module graph from `entries` (paths under `root`): {module: {imported
    modules}}, each a resolved Path; packages are left out. A module esbuild cannot resolve
    or parse fails the build, which is an error here."""
    result = subprocess.run(
        [str(ESBUILD), *(str(Path(entry).relative_to(root)) for entry in entries), "--bundle",
         f"--metafile={workdir / 'meta.json'}", f"--outdir={workdir / 'out'}", "--format=esm",
         "--packages=external", "--loader:.js=jsx", "--loader:.jsx=jsx", "--loader:.css=empty",
         "--loader:.woff2=empty", "--log-level=error"],
        cwd=root, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise ScanError(f"the bundler could not build the graph: {result.stderr.strip()}")
    inputs = json.loads((workdir / "meta.json").read_text())["inputs"]
    return {
        (root / name).resolve(): {(root / imported["path"]).resolve()
                                  for imported in entry["imports"] if not imported.get("external")}
        for name, entry in inputs.items()}


def module_graph(entries, root, workdir):
    """The bundler's graph (`bundler_graph`), cross-checked module by module against the
    import scan (`_imports`): any disagreement is a ScanError. A TypeScript module's
    type-only imports, which the bundler erases, join the graph from the scan, so a layer
    rule holds for types too."""
    graph = bundler_graph(entries, root, workdir)
    for module, imports in list(graph.items()):
        if module.suffix in SOURCE_SUFFIXES:
            scanned = _imports(module, root, values_only=True)
            if scanned != imports:
                raise ScanError(
                    f"{module.name}: the scan and the bundler disagree: only the scan sees "
                    f"{sorted(p.name for p in scanned - imports)}, only the bundler sees "
                    f"{sorted(p.name for p in imports - scanned)}")
            graph[module] = _imports(module, root)
    return graph


def reachable(graph, entry, *, stop=frozenset()):
    """The names of every module of `graph` reachable from `entry` (a name under SRC, or a
    Path), `entry` included. Modules named in `stop` are reached but not followed."""
    start = (entry if isinstance(entry, Path) else SRC / entry).resolve()
    seen, stack = set(), [start]
    while stack:
        module = stack.pop()
        if module in seen:
            continue
        seen.add(module)
        if module.name not in stop:
            stack.extend(graph.get(module, set()) - seen)
    return {module.name for module in seen}


def scan_closure(path, root=CONSOLE):
    """The names of every console module `path` reaches by the import scan (`_imports`, which
    fails closed), followed transitively, `path` included. For a copy of the sources that the
    bundler is not run over (the mutation probes)."""
    seen, stack = set(), [path.resolve()]
    while stack:
        module = stack.pop()
        if module in seen:
            continue
        seen.add(module)
        if module.suffix in SOURCE_SUFFIXES:
            stack.extend(_imports(module, root) - seen)
    return {module.name for module in seen}


def g1_forbidden(names):
    """Of module `names`, those a G1 list module must never reach: page and write modules."""
    return {name for name in names
            if name in WRITE_MODULES or name in SHELL_PAGES or name in TABLES.values()
            or name.endswith("Page.jsx") or name.endswith("-page.tsx")}


@pytest.fixture(scope="module")
def graph(tmp_path_factory):
    """The console's module graph from its entry point and route tables."""
    _require_esbuild()
    entries = [SRC / "main.jsx", *(SRC / table for table in TABLES.values())]
    return module_graph(entries, CONSOLE, tmp_path_factory.mktemp("esbuild"))


# --- The scan's self-tests: small synthetic sources.


def _write(directory, files):
    for name, text in files.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def test_the_import_scan_sees_static_multiline_and_dynamic_imports(tmp_path):
    _write(tmp_path, {
        "a.jsx": 'import React from "react";\nimport {\n  One,\n  Two,\n} from "./b.jsx";\n'
                 'export { Three } from "./c.js";\nimport "./d.css";\n'
                 '/**\n * @param {import("./e.jsx").T} not an import\n */\n'
                 'const later = () => import("./f.jsx");\n'
                 'export const x = 1;\nexport { x as y };\n',
        "b.jsx": "", "c.js": "", "d.css": "", "e.jsx": "", "f.jsx": ""})
    assert {p.name for p in _imports(tmp_path / "a.jsx", tmp_path)} == {
        "b.jsx", "c.js", "d.css", "f.jsx"}


def test_the_import_scan_reads_a_multiline_import_with_quotes_in_its_comments(tmp_path):
    _write(tmp_path, {
        "a.jsx": '// don\'t "import" this; it\'s a comment\n'
                 'import {\n  One, // the "first" one\'s\n  /* it\'s "two" */ Two,\n'
                 '} from "./b.jsx";\n'
                 'const text = "import nothing"; const re = /["\']import/;\n'
                 "/* import('./gone.jsx') */\n"
                 '/*\nimport { Gone } from "./gone.jsx";\n*/\n'
                 "// import me later\n",
        "b.jsx": ""})
    assert {p.name for p in _imports(tmp_path / "a.jsx", tmp_path)} == {"b.jsx"}


def test_the_import_scan_resolves_root_relative_imports_from_the_vite_root(tmp_path):
    _write(tmp_path, {
        "src/deep/a.jsx": 'import { B } from "/src/b.jsx";\nimport "/src/c";\n',
        "src/b.jsx": "", "src/c.js": ""})
    assert {p.name for p in _imports(tmp_path / "src/deep/a.jsx", tmp_path)} == {
        "b.jsx", "c.js"}
    _write(tmp_path, {"src/deep/a.jsx": 'import { B } from "/src/missing.jsx";\n'})
    with pytest.raises(ScanError, match="cannot resolve"):
        _imports(tmp_path / "src/deep/a.jsx", tmp_path)


def test_the_import_scan_reads_plain_template_imports_and_refuses_computed_ones(tmp_path):
    _write(tmp_path, {"a.jsx": "const f = () => import(`./f.jsx`);\n", "f.jsx": ""})
    assert {p.name for p in _imports(tmp_path / "a.jsx", tmp_path)} == {"f.jsx"}
    _write(tmp_path, {"a.jsx": "const f = (name) => import(`./${name}.jsx`);\n"})
    with pytest.raises(ScanError, match="cannot read"):
        _imports(tmp_path / "a.jsx", tmp_path)
    _write(tmp_path, {"a.jsx": "const f = (name) => import(name);\n"})
    with pytest.raises(ScanError, match="cannot read"):
        _imports(tmp_path / "a.jsx", tmp_path)


def test_the_import_scan_refuses_import_meta_glob(tmp_path):
    _write(tmp_path, {"a.jsx": 'const pages = import.meta.glob("./*.jsx");\n', "b.jsx": ""})
    with pytest.raises(ScanError, match="import.meta"):
        _imports(tmp_path / "a.jsx", tmp_path)


# JSX text the lexer cannot tell from code, each before an import on its line (or, for
# `/*`, on the next): the scan misses the import, the bundler does not, and the cross-check
# says so.
JSX_TEXT = {
    "closing tag": 'export const A = () => <div><p>Hi</p>{import("./f.jsx") && 1 / 2}</div>;\n',
    "apostrophe": 'export const A = () => <p>It\'s {import("./f.jsx") && "x"} Ann\'s</p>;\n',
    "url": 'export const A = () => <p>See http://example.com {import("./f.jsx") && 1}</p>;\n',
    "comment opener": ('export const A = () => <p>Use /* for all</p>;\n'
                       'export const later = () => import("./f.jsx");\n'
                       'export const B = () => <p>and */ to end</p>;\n'),
}


@pytest.mark.parametrize("case", sorted(JSX_TEXT))
def test_jsx_text_that_hides_an_import_from_the_scan_fails_the_cross_check(tmp_path, case):
    _require_esbuild()
    _write(tmp_path, {"a.jsx": JSX_TEXT[case], "f.jsx": "export default 1;\n"})
    entry = tmp_path / "a.jsx"
    work = tmp_path / "work"
    work.mkdir()
    # The bundler sees the import ...
    assert (tmp_path / "f.jsx").resolve() in bundler_graph([entry], tmp_path, work)[entry.resolve()]
    # ... so the graph never reads f.jsx as unreachable: the scan's miss is an error.
    with pytest.raises(ScanError, match="disagree"):
        module_graph([entry], tmp_path, work)


def test_the_cross_check_agrees_where_the_scan_reads_every_import(tmp_path):
    _require_esbuild()
    _write(tmp_path, {
        "a.jsx": 'import { B } from "./b.jsx";\nexport const A = () => <p>{B}</p>;\n'
                 'export const later = () => import("./f.jsx");\n',
        "b.jsx": "export const B = 1;\n", "f.jsx": "export default 1;\n"})
    graph = module_graph([tmp_path / "a.jsx"], tmp_path, tmp_path)
    assert reachable(graph, tmp_path / "a.jsx") == {"a.jsx", "b.jsx", "f.jsx"}


def test_the_import_scan_reads_every_console_module():
    # Fail closed over the real sources too: every module lexes and resolves.
    for module in [path for path in SRC.rglob("*") if path.suffix in SOURCE_SUFFIXES]:
        _imports(module)


# --- R4.


def _shell_own(graph):
    """The shell's own modules: those `main.jsx` reaches without entering a route table."""
    return reachable(graph, "main.jsx", stop=set(TABLES.values()))


def _catalog(graph):
    """The design system's model-free members (design tokens, primitives, patterns): they know no
    Photo Wall concept (S1), so they hold no display control and every side shares them."""
    return {module.name for module in graph if _layer(module) in MODEL_FREE}


def _wall_only(graph):
    """The Wall-only closure: what the Wall table reaches, but the shell's own modules, the
    catalog's model-free members and those declared shared with the Show side."""
    return reachable(graph, TABLES["wall"]) - _shell_own(graph) - _catalog(graph) - SHARED_WITH_SHOW - {
        TABLES["wall"]}


@pytest.mark.parametrize("table", ["show", "fleet", "neutral"])
def test_show_fleet_and_neutral_routes_never_reach_the_wall_only_closure(graph, table):
    modules = reachable(graph, TABLES[table])
    assert "routes.js" in modules  # the walk reached past the table itself
    assert not modules & _wall_only(graph), sorted(modules & _wall_only(graph))
    naming = sorted(module.name for module in graph
                    if module.name in modules and CALIBRATION_ROUTE in module.read_text())
    assert naming == [], f"{naming} name the display's calibration route"


def test_the_settings_routes_never_reach_the_wall_only_closure(graph):
    # Settings › Photo library (roadmap 4) is house-wide: it reaches no Frame page or display write.
    modules = reachable(graph, TABLES["settings"])
    assert "photo-library-page.tsx" in modules  # the walk reached past the table itself
    assert not modules & _wall_only(graph), sorted(modules & _wall_only(graph))
    assert not any(CALIBRATION_ROUTE in module.read_text() for module in graph if module.name in modules)


def test_the_shell_reaches_the_wall_only_closure_only_through_the_wall_routes(graph):
    # From the entry point, with the Wall table reached but not followed: the shell's own
    # modules (App, Shell, the Wall's memory) import nothing only the Wall needs.
    modules = reachable(graph, "main.jsx", stop={TABLES["wall"]})
    assert {"Shell.jsx", TABLES["wall"]} <= modules
    assert not modules & _wall_only(graph), sorted(modules & _wall_only(graph))


def test_the_modules_shared_with_the_show_side_are_declared_and_control_nothing(graph):
    # The declared sharing is exactly what the Show and neutral sides reach of the Wall's
    # closure (a module no longer shared is taken off), and none of it is a display control.
    wall = reachable(graph, TABLES["wall"]) - _shell_own(graph)
    shown = (reachable(graph, TABLES["show"]) | reachable(graph, TABLES["fleet"])
             | reachable(graph, TABLES["settings"]) | reachable(graph, TABLES["neutral"]))
    assert wall & shown - _catalog(graph) == SHARED_WITH_SHOW
    assert not (SHARED_WITH_SHOW | _catalog(graph)) & DISPLAY_CONTROLS


def test_the_wall_routes_do_reach_display_controls(graph):
    # Positive control: the closure holds the Frame page, its Position tab and the calibration
    # write, where they are meant to be.
    assert DISPLAY_CONTROLS <= _wall_only(graph)
    assert any(CALIBRATION_ROUTE in module.read_text() for module in graph
               if module.name in _wall_only(graph))


# --- G1.


@pytest.mark.parametrize("name", G1_LIST_MODULES)
def test_g1_list_modules_reach_no_page_and_no_write_module(graph, name):
    modules = reachable(graph, name)
    assert Path(name).name in modules and len(modules) > 1  # the walk reached past the module itself
    reached = modules - {Path(name).name}
    assert not g1_forbidden(reached), sorted(g1_forbidden(reached))


def test_g1_list_modules_are_in_the_graph_and_the_homes_do_reach_writes(graph):
    # Positive controls: every listed module is one the console builds (a renamed file cannot
    # drop out of the check silently), and the homes the lists link to own the writes.
    names = {module.name for module in graph}
    assert {Path(name).name for name in G1_LIST_MODULES} <= names
    assert "apiWrite.js" in reachable(graph, "pages/node-page.tsx")
    assert "framesApi.js" in reachable(graph, "LayoutEditor.jsx")


def test_g1_catches_a_list_module_reaching_the_polling_hook(tmp_path):
    # A mutation of the guarded files, in a copy: the lookup's module importing the
    # polling hook again (as batch 4 first did) puts the write primitive in the closure of
    # every list that reads it, and the check names it.
    src = tmp_path / "src"
    shutil.copytree(SRC, src)
    assert not g1_forbidden(scan_closure(src / "domain/port-choice.ts", tmp_path))
    lookup = src / "domain/hosts-read.ts"
    lookup.write_text('import { useFleetHosts } from "../fleetHosts.js";\n' + lookup.read_text())
    for name in ("domain/hosts-read.ts", "domain/port-choice.ts"):
        assert "apiWrite.js" in g1_forbidden(scan_closure(src / name, tmp_path)), name


@pytest.mark.parametrize("table", sorted(TABLES))
def test_each_route_table_takes_its_sections_and_samples_from_its_own_group(table):
    source = (SRC / TABLES[table]).read_text()
    declared = re.findall(r'^\s*section: "([\w-]+)",$', source, re.M)
    referenced = re.findall(r'\bSAMPLES\.(\w+)(?:\.(\w+)\b|\["([\w-]+)"\])', source)
    referenced = [(group, dotted or quoted) for group, dotted, quoted in referenced]
    assert declared and sorted(declared) == sorted(SAMPLES[table])
    assert referenced == [(table, section) for section in declared]


def test_every_section_is_in_exactly_one_route_table():
    sections = [section for group in SAMPLES.values() for section in group]
    assert sorted(sections) == sorted(
        ["now", "scenes", "never-show", "schedule", "sources", "wall", "hardware", "releases",
         "photo-library", "photo-fit", "house", "lights", "home-assistant", "paper-profiles", "notifications",
         "people-and-access", "home"])


ROUND_TRIP = r"""
const { parseRoute, formatRoute, sameRoute, landingRoute, SECTIONS, TABS } =
  await import(process.argv[1]);
const input = JSON.parse(process.argv[2]);
const out = {};
out.sections = SECTIONS;
out.samples = input.samples.map((path) => {
  const route = parseRoute(path);
  return { path, route, formatted: route === null ? null : formatRoute(route) };
});
out.roundTrips = input.routes.map((route) => {
  const hash = formatRoute(route);
  return { hash, same: sameRoute(parseRoute(hash), route) };
});
out.invalidHashes = input.invalidHashes.map((hash) => parseRoute(hash));
out.invalidRoutes = input.invalidRoutes.map((route) => {
  try { formatRoute(route); return "formatted"; } catch { return "refused"; }
});
out.landing = [landingRoute(), landingRoute(0), landingRoute(5)];
out.oldFacets = ["status", "binding", "calibration", "nowshowing", "commissioning"].map(
  (facet) => parseRoute(`#/wall/frames/x/${facet}`));
out.noTab = parseRoute("#/wall/frames/x");
out.tabs = TABS;
out.layout = { hash: formatRoute({ section: "wall", mode: "layout" }),
               route: parseRoute("#/wall/layout") };
out.targetRoute = formatRoute({ section: "scenes", flow: "new", step: "kind",
                                initialTarget: "frame_one" });
out.equipment = parseRoute("#/equipment");
out.badTargetRoute = (() => { try {
  return formatRoute({ section: "scenes", flow: "new", step: "kind", initialTarget: "old:frame" });
} catch { return "refused"; } })();
console.log(JSON.stringify(out));
"""

ROUTES = [
    {"section": section} for section in
    ("now", "scenes", "never-show", "schedule", "sources", "wall", "hardware", "releases", "photo-library",
     "photo-fit", "lights", "home-assistant", "paper-profiles", "notifications", "people-and-access", "home")
] + [
    {"section": "now", "flow": "show", "step": "scene", "initialTarget": "hall"},
    {"section": "hardware", "id": "device-" + "a" * 64},
    {"section": "hardware", "id": "a/b ç?#%"},
    {"section": "hardware", "id": "device-a", "part": "node"},
    {"section": "hardware", "id": "device-a", "part": "player"},
    {"section": "hardware", "id": "device-a", "part": "HDMI-A-1"},
    {"section": "hardware", "id": "a/b ç", "part": "not/a part?"},
    {"section": "now", "flow": "show", "step": "review"},
    {"section": "scenes", "flow": "new", "step": "kind"},
    {"section": "scenes", "flow": "new", "step": "kind", "initialTarget": "portrait-1"},
    {"section": "scenes", "flow": "new", "step": "edit"},
    {"section": "scenes", "id": "new", "flow": "edit", "step": "review"},
    {"section": "scenes", "id": "lobby/evening ç?#%", "flow": "edit", "step": "frames"},
    {"section": "sources", "flow": "new", "step": "name"},
    {"section": "sources", "id": "all-photos", "flow": "edit", "step": "review"},
    {"section": "schedule", "flow": "new", "step": "when"},
    {"section": "schedule", "id": "evening/program", "flow": "edit", "step": "review"},
    {"section": "wall", "id": "reception north", "tab": "position"},
    {"section": "wall", "id": "a/b", "tab": "hardware"},
    {"section": "wall", "id": "frames", "tab": "overview"},
    {"section": "wall", "id": "layout", "tab": "picture"},
    {"section": "wall", "mode": "layout"},
    {"section": "releases", "flow": "update", "id": "v0.15.0"},
    {"section": "releases", "flow": "update", "id": "v1/rc ç?#%"},
    {"section": "releases", "flow": "update", "id": "v1", "skipped": ["player/two ç", "try", "skip"]},
    {"section": "releases", "flow": "update", "id": "v1", "skipped": []},
]
INVALID_HASHES = [
    "", "#", "#/", "#/nope", "#now", "#/now/", "#//now", "#/wall/frames/x/bogus",
    "#/wall/layout/x", "#/wall/bogus", "#/now/layout", "#/wall/layout?target=x",
    "#/wall/x/hardware", "#/equipment/new/x", "#/now/new/x", "#/equipment/x",
    "#/equipment?target=x", "#/players/a/b", "#/players/x?target=y",
    "#/scenes/new", "#/wall/frames/%E0%A4%A/hardware",
    "#/scenes/new/kind?target=bad%20id", "#/scenes/new/kind?target=x&target=y",
    "#/scenes/new/kind?other=x", "#/scenes/new/kind?target=legacy%3Aframe",
    "#/sources/new/name?target=frame",
    "#/releases/update", "#/releases/update/v1/try", "#/releases/update/v1/other/p",
    "#/releases/update/v1/try/p/x", "#/releases/v1", "#/releases/update/v1?target=x",
    # Try left with the app operations (S4c-2a-iii): a tried Player is no longer a route.
    "#/releases/update/v1/try/p", "#/releases/update/v1/try/p/skip/q",
    "#/releases/update/v1/skip", "#/releases/update/v1/try/p/skip", "#/releases/update/v1/skip/a/a",
    "#/releases/update/v1/skip/a?target=x",
    # No aliases and no Players list: the retired Equipment and Players pages' bookmarks are gone,
    # and one Pi has one page (one-pi-page S3): its Software and screens page's bookmark is gone too.
    "#/players", "#/equipment", "#/players?pi=x", "#/players/device-" + "a" * 64, "#/players/x",
    # The Hardware list has no focus (decision 0038, step 6): every Node is on it, worst first.
    "#/hardware?pi=x", "#/hardware?other=x",
    "#/hardware/x?pi=y", "#/hardware/a/b/c", "#/hardware/a/", "#/hardware/a/b?pi=y", "#/now?pi=x", "#/releases?pi=x",
]
INVALID_ROUTES = [
    {"section": "nope"}, {"section": "now", "tab": "hardware", "id": "x"},
    {"section": "wall", "id": "x"}, {"section": "wall", "id": "x", "tab": "bogus"},
    {"section": "wall", "id": "x", "tab": "status"}, {"section": "wall", "id": "x", "facet": "status"},
    {"section": "wall", "mode": "layout", "id": "x"}, {"section": "now", "mode": "layout"},
    {"section": "wall", "mode": "bogus"}, {"section": "wall", "mode": "layout", "tab": "overview"},
    {"section": "now", "flow": "new", "step": "x"}, {"section": "scenes", "flow": "edit",
                                                    "step": "x"},
    {"section": "scenes", "flow": "new", "step": ""}, {"section": "now", "extra": 1}, None,
    {"section": "equipment"}, {"section": "scenes", "id": "x"},
    {"section": "players", "id": "x", "tried": "p"}, {"section": "releases", "flow": "update"},
    {"section": "releases", "flow": "update", "id": "v1", "tried": "p"},
    {"section": "scenes", "flow": "update", "id": "x"},
    {"section": "players", "id": "x", "skipped": ["p"]},
    {"section": "releases", "flow": "update", "id": "v1", "skipped": ["a", "a"]},
    {"section": "releases", "flow": "update", "id": "v1", "skipped": [""]},
    {"section": "players"}, {"section": "hardware", "id": "x", "pi": "y"}, {"section": "now", "pi": "x"},
    {"section": "hardware", "pi": "x"},
    # A part is a Node's page's own: never without the Node, nor on another section.
    {"section": "hardware", "part": "node"}, {"section": "hardware", "id": "x", "part": ""},
    {"section": "releases", "part": "node"}, {"section": "wall", "id": "x", "tab": "overview", "part": "node"},
    {"section": "scenes", "flow": "new", "step": "kind", "initialTarget": "x", "pi": "y"},
]


def test_routes_parse_format_and_round_trip():
    _require_node()
    samples = [path for group in SAMPLES.values() for paths in group.values() for path in paths]
    result = subprocess.run(
        ["node", "--input-type=module", "-e", ROUND_TRIP, "--", (SRC / "routes.js").as_uri(),
         json.dumps({"samples": samples, "routes": ROUTES, "invalidHashes": INVALID_HASHES,
                     "invalidRoutes": INVALID_ROUTES})],
        capture_output=True, text=True, timeout=30, check=True)
    out = json.loads(result.stdout)
    assert sorted(out["sections"]) == sorted(
        section for group in SAMPLES.values() for section in group)
    for group in SAMPLES.values():
        for section, paths in group.items():
            for path in paths:
                [sample] = [s for s in out["samples"] if s["path"] == path]
                # Each sample is a canonical route of its own section.
                assert sample["route"] is not None and sample["route"]["section"] == section, path
                assert sample["formatted"] == path
    assert all(trip["same"] for trip in out["roundTrips"]), out["roundTrips"]
    assert out["invalidHashes"] == [None] * len(INVALID_HASHES)
    assert out["invalidRoutes"] == ["refused"] * len(INVALID_ROUTES)
    # The landing route is always Home, with no Frames and with five (decision 0036).
    assert out["landing"] == [{"section": "home"}] * 3
    # No aliases (owner rule): the retired Equipment page's bookmark parses to nothing.
    assert out["equipment"] is None
    # No aliases (owner rule): the retired Inspector facets' bookmarks parse to nothing.
    assert out["oldFacets"] == [None] * 5
    # A Frame route with no tab opens Overview; it is never formatted.
    assert out["noTab"] == {"section": "wall", "id": "x", "tab": "overview"}
    assert out["tabs"] == ["overview", "position", "lighting", "picture", "power", "hardware"]
    assert out["layout"] == {"hash": "#/wall/layout", "route": {"section": "wall", "mode": "layout"}}
    assert out["targetRoute"] == "#/scenes/new/kind?target=frame_one"
    assert out["badTargetRoute"] == "refused"


# --- S1: the catalog layers' imports point down only (console design system).

# Top to bottom; a layer imports its own and the layers below it.
LAYERS = ("pages", "domain", "patterns", "ui", "design")
# Layers that know no Photo Wall concept: they import no console module outside the layers.
MODEL_FREE = {"patterns", "ui", "design"}
MODELS = {"facts.js", "health.js", "join.js", "players.js", "routes.js"}
# What a page or a domain component may import from outside the catalog: the models, the node
# read and the one polled read (hooks, no markup), the one request function, Central's generated
# contract, the one time formatter and the copy homes (no markup). Anything else that renders markup
# is a legacy module.
PAGE_IMPORTS = MODELS | {"nodeRead.js", "polledRead.js", "apiWrite.js", "contract.ts", "timeWords.js", "showWords.js",
                         "powerWords.js"}
# Legacy modules that render markup a page or domain module may still compose: none. The Pi page's
# confirms moved from ConfirmAction.jsx to SaveDialog (one-pi-page S3; .claude/errata.md
# E-CDS-FIX-1 declared the last of them).
LEGACY_MARKUP: set[str] = set()
# The Frame page's modules, each with the legacy modules it alone may import, until they move
# to the catalog: the page composes the bind chooser and the live adjustment (a hook); the
# Overview the read-only explanation the Now page shares and the Frame id rule; the Frame profile its write and refresh-after-write; the live adjustment's
# view the hook's type. No other page or domain module may import any of them.
FRAME_PAGE_IMPORTS = {
    "frame-page.tsx": {"BindingFacet.jsx", "liveAdjustment.js", "pictureSession.js", "framesApi.js", "useMutate.js",
                       "homeCommands.js"},
    # The Picture tab (1c K1): its routes, the session hook's type and a display level's words
    # (0022 R11); Position (render redesign S5): the placement rule it judges every change by.
    "frame-picture.tsx": {"pictureApi.js", "pictureSession.js", "levelWords.js", "displaySetupApi.ts"},
    # The measured pass of Set up this display (decision 0041): its routes.
    "measured-setup.tsx": {"displaySetupApi.ts"},
    # The Position as a box (frame box run fb-4): its pixels, moves and words, the editor's and
    # History's one home, by the same rule.
    "position-box.ts": {"placement.js"},
    # A Frame's setup (decisions 0048, 0066): its routes, behind the one hook that drives it.
    "use-frame-setup.ts": {"frameSetupApi.ts"},
    "frame-overview.tsx": {"PrecedenceExplanation.jsx", "frameIds.js"},
    # The Hardware tab's Frame facts (frame box run fb-11, fb-14): the Shows videos write and
    # refresh-after-write, and the box's size on the Display (placement.js).
    "frame-facts.tsx": {"framesApi.js", "useMutate.js"},
    # A Frame's two sizes in one wording (Position and Hardware tabs): the box's size on the Display.
    "frame-size-facts.tsx": {"placement.js"},
    # The Hardware tab's turn control (render redesign S5): its write and refresh-after-write.
    "frame-turn.tsx": {"framesApi.js", "useMutate.js"},
    # The Hardware tab's Display (1b K1, E-1B-K1-1): its read and polling, and the route change
    # to Position (the display-changed card asks only for the Position check, frame box run fb-11).
    "frame-display.tsx": {"displayApi.js", "useRoute.js", "useSnapshot.js"},
    "live-adjustment.tsx": {"liveAdjustment.js"},
    # Central in words (decision 0038, step 6): the type of the shell's /healthz read.
    "central-words.ts": {"useSnapshot.js"},
    "frame-power.tsx": {"powerApi.js"},
    # The Picture and Position tabs' Histories (configuration snapshots K1, K2): their reads (with
    # their polling), the picture routes' types (a Restore's answer) and the live adjustment's
    # refusal words.
    "picture-history.tsx": {"historyApi.js", "pictureApi.js"},
    "position-history.tsx": {"historyApi.js", "liveAdjustment.js"},
}
# Roadmap 4's photo library pages, each with the legacy modules it alone may import: their routes
# (libraryApi.js, photoSourcesApi.js) and hooks.
PHOTO_PAGE_IMPORTS = {
    "photo-library-page.tsx": {"libraryApi.js"},
    "photo-source-page.tsx": {"libraryApi.js", "photoSourcesApi.js", "useDraftPool.js", "useSourceCheck.js"},
    # A Source's words have one home (sourceWords.js), which the Show side's models read too.
    "source-pool-view.tsx": {"sourceWords.js"},
    "source-query-editor.tsx": {"sourceWords.js"},
    # A saved Source as a card (follow-ups D1): its counts and first photos (its pool route).
    "source-card.tsx": {"photoSourcesApi.js", "sourceWords.js"},
    # A Scene as a card of its photos: what feeds it, and its first Source's photos from the one
    # place that reads and holds them for every list (source-photos.ts).
    "scene-card.tsx": {"sceneTargets.js", "sourceNames.js", "sourceWords.js"},
    "source-photos.ts": {"photoSourcesApi.js"},
    # How a selection fits the Frames (follow-ups C1): the fit analysis and settings routes,
    # and a Source's plain name (a Scene names a Source's revision). Every Fit board host reads
    # through this one module; the Frame page's Photos among them (domain/frame-photos.tsx).
    "photo-fit.ts": {"photoFitApi.js", "sourceNames.js"},
    # The photo sheet (follow-ups C2): one photo's facts and Immich's copies.
    "photo-sheet.tsx": {"libraryApi.js"},
    # A failed check as the error template where a Source is chosen or shown (Scene, Show now).
    "source-check-problem.tsx": {"sourceWords.js"},
    # What the last planning pass could not do with a Scene's photos names the Source it was.
    # A Frame's queue (0067): the photos that are added are picked from a Source's pool.
    "frame-queue-section.tsx": {"photoSourcesApi.js"},
    # The saved Sources a Node can ask for itself, by name, from the snapshot (0063, 0067).
    "source-choices.ts": {"sourceNames.js"},
    "scene-photo-lines.ts": {"sourceNames.js"},
}
# Power and the week's pages, each with the legacy modules it alone may import: their routes and
# the one polled read. The Frame's Why reads its power result (powerApi.js) and the house's zone.
POWER_WEEK_IMPORTS = {
    "week-page.tsx": {"houseApi.js", "powerScheduleApi.js", "weekApi.js"},
    # A save tells the shell's house clock to read again (houseClock.js).
    "house-settings-page.tsx": {"houseApi.js", "houseClock.js"},
    "frame-why.tsx": {"houseApi.js", "whyApi.js"},
}
DECLARED_IMPORTS = {**FRAME_PAGE_IMPORTS, **PHOTO_PAGE_IMPORTS, **POWER_WEEK_IMPORTS}


def _layer(module, src=SRC):
    """The catalog layer `module` belongs to, or None for any other console module."""
    try:
        parts = module.resolve().relative_to(src.resolve()).parts
    except ValueError:
        return None
    return parts[0] if len(parts) > 1 and parts[0] in LAYERS else None


def layer_violations(graph, src=SRC):
    """Every (module, import) edge of `graph` that breaks S1, as names relative to `src`."""
    found = []
    for module, imports in graph.items():
        layer = _layer(module, src)
        if layer is None:
            continue  # a legacy module may import any layer
        for imported in imports:
            target = _layer(imported, src)
            if target is None:
                broken = layer in MODEL_FREE
            else:
                broken = LAYERS.index(target) < LAYERS.index(layer)
            if broken:
                found.append((str(module.resolve().relative_to(src.resolve())),
                              str(imported.resolve().relative_to(src.resolve()))))
    return sorted(found)


def _layer_modules(src=SRC):
    return sorted(path for layer in LAYERS if (src / layer).is_dir()
                  for path in (src / layer).rglob("*") if path.suffix in SOURCE_SUFFIXES)


@pytest.fixture(scope="module")
def layer_graph(tmp_path_factory):
    """Every catalog module's imports, its type-only ones included."""
    _require_esbuild()
    return module_graph(_layer_modules(), CONSOLE, tmp_path_factory.mktemp("layers"))


def test_catalog_imports_point_down_only(layer_graph):
    assert {"button.tsx", "dialog.tsx", "table.tsx", "tokens.ts"} <= {
        module.name for module in layer_graph}  # the walk reached the catalog
    assert layer_violations(layer_graph) == []


def test_primitives_and_patterns_import_no_console_model(layer_graph):
    reached = {imported.name for module, imports in layer_graph.items()
               if _layer(module) in MODEL_FREE for imported in imports}
    assert not reached & MODELS, sorted(reached & MODELS)


def test_a_layer_rule_break_is_found(tmp_path):
    # Guards the check: an upward import, a primitive's type-only import of a model, and an
    # alias import upward are each a violation; a downward import and a domain component
    # reading a model are not.
    _require_esbuild()
    _write(tmp_path, {
        "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}',
        "src/facts.js": "export const f = 1;\n",
        "src/design/tokens.ts": "export type Severity = 'ok';\nexport const S = 1;\n",
        "src/ui/chip.tsx": 'import type { Severity } from "../design/tokens";\n'
                           'import { Page } from "../pages/Page";\n'
                           'export const Chip = (s: Severity) => Page(s);\n',
        "src/ui/fact.tsx": 'import { type F } from "../facts.js";\nexport const x = 1 as unknown as F;\n',
        "src/patterns/list.tsx": 'import { D } from "@/domain/D";\nexport const L = D;\n',
        "src/domain/D.tsx": 'import { f } from "../facts.js";\nimport { S } from "../design/tokens";\n'
                            "export const D = f + S;\n",
        "src/pages/Page.tsx": 'import { D } from "../domain/D";\nexport const Page = (x: unknown) => [x, D];\n',
    })
    src = tmp_path / "src"
    graph = module_graph(_layer_modules(src), tmp_path, tmp_path)
    assert layer_violations(graph, src) == [
        ("patterns/list.tsx", "domain/D.tsx"),
        ("ui/chip.tsx", "pages/Page.tsx"),
        ("ui/fact.tsx", "facts.js"),
    ]


def _context(module, src=SRC):
    """The domain context folder `module` sits in (src/domain/<context>/), or None."""
    try:
        parts = module.resolve().relative_to((src / "domain").resolve()).parts
    except ValueError:
        return None
    return parts[0] if len(parts) > 1 else None


def context_violations(graph, src=SRC):
    """Every (module, import) edge where a module in one domain context's folder imports a module
    in another's: S1's one domain per component. A story composes fixtures and is not held to it."""
    found = []
    for module, imports in graph.items():
        own = _context(module, src)
        if own is None or module.name.endswith(".stories.tsx"):
            continue
        for imported in imports:
            other = _context(imported, src)
            if other is not None and other != own:
                found.append((str(module.resolve().relative_to(src.resolve())),
                              str(imported.resolve().relative_to(src.resolve()))))
    return sorted(found)


def test_a_domain_context_imports_no_other_context(layer_graph):
    assert {"room-lights", "frame-lighting", "home-assistant"} <= {
        _context(module) for module in layer_graph}  # the walk reached the contexts
    assert context_violations(layer_graph) == []


def test_a_cross_context_import_is_found(tmp_path):
    # Guards the check: a context's module importing another context's is a violation; a flat
    # domain module, a story and a module of the same context are not.
    _require_esbuild()
    _write(tmp_path, {
        "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}',
        "src/domain/shared.ts": "export const s = 1;\n",
        "src/domain/a/model.ts": 'import { s } from "../shared";\nexport const a = s;\n',
        "src/domain/a/view.tsx": 'import { a } from "./model";\nimport { b } from "../b/model";\nexport const v = a + b;\n',
        "src/domain/a/view.stories.tsx": 'import { b } from "../b/model";\nexport const st = b;\n',
        "src/domain/b/model.ts": "export const b = 2;\n",
    })
    src = tmp_path / "src"
    graph = module_graph(_layer_modules(src), tmp_path, tmp_path)
    assert context_violations(graph, src) == [("domain/a/view.tsx", "domain/b/model.ts")]


def test_the_truth_kinds_token_list_is_the_fact_models():
    # tokens.ts names a tone per truth kind; facts.js owns the kinds (S1 keeps the two apart).
    tokens = re.search(r"TRUTH_KINDS = \[([^\]]*)\]", (SRC / "design/tokens.ts").read_text())
    kinds = re.search(r"const KINDS = new Set\(\[([^\]]*)\]\)", (SRC / "facts.js").read_text())
    assert tokens and kinds
    assert re.findall(r'"(\w+)"', tokens.group(1)) == re.findall(r'"(\w+)"', kinds.group(1))


def test_pages_and_domain_components_import_only_models_and_declared_legacy_markup(layer_graph):
    # A page composes the catalog and reads models: it never imports a legacy module that
    # renders markup (and styles it with the legacy sheet), except the declared ones; each
    # Frame page module imports exactly its own declared set, and no other module any of it.
    legacy, frame = set(), {}
    for module, imports in layer_graph.items():
        if _layer(module) not in ("pages", "domain"):
            continue
        extra = {imported.name for imported in imports if _layer(imported) is None} - PAGE_IMPORTS
        if module.name in DECLARED_IMPORTS:
            frame[module.name] = extra
        else:
            legacy |= extra
    assert legacy == LEGACY_MARKUP, sorted(legacy)
    assert frame == DECLARED_IMPORTS, frame


def test_one_page_owns_a_nodes_reboot_retire_restart_and_ports(graph):
    # H1, one-pi-page S3, decision 0038: one page per Node holds everything done to it, each layer its
    # own section; no other module renders a Node's Retire or Disconnect every Frame.
    assert not (SRC / "PlayerPage.jsx").exists()
    page = set(re.findall(r"\w+", (SRC / "pages/node-page.tsx").read_text()))
    assert {"PiProgress", "NodeLayer", "PlayerLayer", "PortLayer", "RetireDialog", "DisconnectAllDialog"} <= page
    assert '"restart-player"' in (SRC / "pages/node-page.tsx").read_text()
    confirm = (SRC / "ConfirmAction.jsx").read_text()
    for gone in ("retireRequest", "unbindAllRequest"):
        assert not re.search(rf"export function {gone}\b", confirm), gone
