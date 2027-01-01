"""A Node and a Frame are called by their names wherever a person reads them (decision 0064): the console's "said"
rule is the contracts' one, and no console source makes a name of an id. What the pages then show is
tests/browser/test_names_everywhere_browser.py's.

Mutation probes: write `Frame ${frame.id}` in any console source -> the scan fails; anchor either rule at the
name's start -> "Hall Node" fails."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from test_console_flow import _require_node

from contracts.node_names import frame_said, node_said

SRC = Path(__file__).resolve().parents[1] / "central/console/src"
NAMES = ("Mantel", "Hall Node", "Node 28d0c1", "Frame 3", "Left Frame", "Nodes", "Framed", "hall node", "Nodeé", "éFrame", "Node and Frame")
# `Frame ${id}`, `name ?? frame.id`, `named.get(id) || frameId`: a name made of an id, in code.
MADE = (re.compile(r"\b(?:Frame|Node) \$\{[^}]*(?:\bid|Id|_id|serial)\b[^}]*\}"),
        re.compile(r"(?:[nN]ames?(?:\[[^\]]*\]|\.get\([^()]*\))?|label)\s*(?:\?\?|\|\|)\s*(?:[\w.?]*\.)?(?:id|frameId|frame_id|deviceId|device_id|serial)\b"))
LIGHTS = {"domain/room-lights/model.ts"}              # its ids are Room lights
SAID = """
const { nodeSaid, frameSaid } = await import(process.argv[1]);
console.log(JSON.stringify(JSON.parse(process.argv[2]).map((name) => [nodeSaid(name), frameSaid(name)])));
"""


def test_the_console_says_which_kind_is_meant_by_the_contracts_rule():
    _require_node()
    told = subprocess.run(["node", "--input-type=module", "-e", SAID, "--", (SRC / "domain/fed-frame.ts").as_uri(), json.dumps(NAMES)],
                          capture_output=True, text=True, timeout=30, check=True)
    assert json.loads(told.stdout) == [[node_said(name), frame_said(name)] for name in NAMES]


@pytest.mark.parametrize(("name", "node", "frame"), [
    ("Mantel", "Node Mantel", "Frame Mantel"), ("Hall Node", "Hall Node", "Frame Hall Node"), ("Frame 3", "Node Frame 3", "Frame 3")])
def test_a_name_that_says_its_kind_already_stays(name, node, frame):
    assert (node_said(name), frame_said(name)) == (node, frame)


def test_no_console_source_makes_a_name_of_an_id():
    made = [f"{path.relative_to(SRC)}:{number}: {line.strip()}"
            for path in sorted(SRC.rglob("*")) if path.suffix in {".ts", ".tsx", ".js", ".jsx"} and ".stories." not in path.name
            and str(path.relative_to(SRC)) not in LIGHTS
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if any(pattern.search(line) for pattern in MADE)]
    assert made == []
