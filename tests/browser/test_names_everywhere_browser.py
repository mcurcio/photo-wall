"""Every page of the console calls each Node and Frame by its name and nothing else (decision 0064), in a house
where a person has renamed them all, a Node as the Frame it feeds: no id, serial, port name or earlier name in
any text, label or title, and none left unnamed. tests/test_names_everywhere.py holds the source to the same.

Mutation probes: show `frame.id` for its name on any page -> that page fails; leave the title's name out of
`SAID` -> the Frame page's old title is not seen."""
from __future__ import annotations

import os
import re

import pytest
from console_tasks import connect, visit
from lived_in_house import NAMES, lived_in_server, routes, settings
from test_console_phone_rules_browser import _Reads

pytestmark = pytest.mark.skipif(os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1", reason="set PHOTO_WALL_BROWSER_TESTS=1")

FRAMES = {"fireplace": "Mantel", "left": "Sofa side", "right": "Window side", "hall": "Entry", "stairs": "Steps", "landing": "Upper"}
NODES = {"chimney": "Mantel", "sofa": "Sofa side", "hall": "Entry", "landing": "Upper"}
WORDS = frozenset({"left", "right"})            # two Frames' ids, and words of the console
FIXED = {"releases": ("Hall",)}                 # the Releases page's Nodes are the fixture's own (releases_fixture.py)
# All the page says: each text, and what a screen reader or a hover says.
SAID = """() => {
  const said = [document.title], texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) if (!texts.currentNode.parentElement.closest('script,style')) said.push(texts.currentNode.data);
  for (const name of ['aria-label', 'title', 'alt', 'placeholder'])
    for (const each of document.querySelectorAll(`[${name}]`)) said.push(each.getAttribute(name));
  return [...new Set(said.map((each) => each.trim()).filter(Boolean))];
}"""
PARTS = 3      # the pages in shares, so that they run side by side


def _never(pis) -> dict[str, re.Pattern[str]]:
    """What no page may say, by what it is."""
    def any_of(words):
        return re.compile("|".join(rf"\b{re.escape(word)}\b" for word in sorted(words)))
    return {
        "a Frame's id": any_of(set(FRAMES) - WORDS), "a Frame's earlier name": any_of(set(NAMES.values())),
        "a Node's id or serial": re.compile("|".join(["device-[0-9a-f]", *(re.escape(pi.serial[-6:]) for pi in pis.values())])),
        "a target or a port's key": re.compile(r"frame:|HDMI-A"), "no name": re.compile(r"\bUnknown (?:Frame|Node)\b"),
    }


# One of the leg's slower cases: split across its shards (support/shards.py).
@pytest.mark.shard_each_case
@pytest.mark.parametrize("part", range(PARTS))
@pytest.mark.parametrize("trouble", [False, True], ids=["well", "trouble"])
def test_every_page_calls_each_node_and_frame_by_its_name(page, registry, trouble, part):
    leaks, heard = [], set()
    with lived_in_server(registry, page, trouble=trouble) as (origin, _house, pis):
        for frame_id, name in FRAMES.items():
            registry.rename_frame(frame_id, name, by="console")
        for key, name in NODES.items():
            registry.name_node(pis[key].device_id, name, by="console")
        never, reads = _never(pis), _Reads(page)
        connect(page, origin)
        settings(page, origin)
        pages = routes(pis) | {f"node-{key}": f"#/hardware/{pis[key].device_id}" for key in ("hall", "landing")} | {
            f"frame-{frame}-{tab}": f"#/wall/frames/{frame}/{tab}"
            for frame in ("hall", "landing") for tab in ("overview", "power", "picture", "hardware")}
        for where, route in list(pages.items())[part::PARTS]:
            visit(page, route)
            reads.settle()
            said = page.evaluate(SAID)
            heard.update(said)
            for what, pattern in never.items():
                for each in said:
                    found = pattern.search(each)
                    if found is not None and found[0] not in FIXED.get(where, ()):
                        leaks.append(f"{where}: {what}: {each[:160]!r}")
    assert not leaks, "\n".join(leaks)
    assert "Mantel" in heard                    # the names reached the pages
