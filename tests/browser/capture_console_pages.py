"""Pictures of every page of the console on a lived-in house (lived_in_house.py), on a phone and wide.

Not a test (no `test_` prefix, so CI never collects it). Run it by path, against a built console and the
test database, as the browser tier runs (AGENTS.md Verify):

    PHOTO_WALL_BROWSER_TESTS=1 PHOTO_WALL_EVIDENCE_DIR=/tmp/pages .venv/bin/python scripts/test_local.py -q \\
        tests/browser/capture_console_pages.py --browser chromium -n 4

$PHOTO_WALL_EVIDENCE_PAGES names some pages only ("home,now"); $PHOTO_WALL_EVIDENCE_SCHEMES the schemes ("dark").
"""
import json
import os
from pathlib import Path

import pytest
from console_tasks import axe_violations, connect, visit
from lived_in_house import lived_in_server, routes, settings

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

OUT = Path(os.environ.get("PHOTO_WALL_EVIDENCE_DIR", "docs/evidence/console-pages"))
ONLY = [name for name in os.environ.get("PHOTO_WALL_EVIDENCE_PAGES", "").split(",") if name]
SCHEMES = os.environ.get("PHOTO_WALL_EVIDENCE_SCHEMES", "dark,light").split(",")
SIZES = {"phone": (390, 844), "wide": (1280, 900)}

MEASURE = """() => {
  const shown = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const small = [...document.querySelectorAll('main button, main a, main select, main input, main summary, header button, header a')]
    .filter(shown).map((e) => { const t = e.closest('label') ?? e; const r = t.getBoundingClientRect();
      return {tag: e.tagName, text: (e.getAttribute('aria-label') ?? e.innerText ?? e.type ?? '').slice(0, 50), w: Math.round(r.width), h: Math.round(r.height), inline: getComputedStyle(e).display === 'inline'}; })
    .filter((t) => t.h < 40 && !t.inline);
  return {height: document.documentElement.scrollHeight, overflow: document.documentElement.scrollWidth - innerWidth, small};
}"""


@pytest.mark.parametrize("trouble", [False, True], ids=["well", "trouble"])
@pytest.mark.parametrize("scheme", SCHEMES)
@pytest.mark.parametrize("size", list(SIZES))
def test_every_page(page, registry, size, scheme, trouble):
    OUT.mkdir(parents=True, exist_ok=True)
    width, height = SIZES[size]
    page.set_viewport_size({"width": width, "height": height})
    page.emulate_media(color_scheme=scheme)
    found = {}
    with lived_in_server(registry, page, trouble=trouble) as (origin, _house, pis):
        connect(page, origin)
        settings(page, origin)
        chosen = {name: route for name, route in routes(pis).items()
                  if (not ONLY or name in ONLY) and (not trouble or name in ("home", "now", "hardware", "wall", "frame-overview"))}
        for name, route in chosen.items():
            visit(page, route)
            page.wait_for_timeout(700)
            page.evaluate("window.scrollTo(0, 0)")
            key = f"{name}{'-trouble' if trouble else ''}-{size}"
            found[key] = page.evaluate(MEASURE) | ({"axe": axe_violations(page)} if scheme == "dark" else {})
            page.screenshot(path=str(OUT / f"{key}.{scheme}.png"), full_page=True, animations="disabled", caret="hide")
    (OUT / f"measured-{size}-{scheme}-{'trouble' if trouble else 'well'}.json").write_text(json.dumps(found, indent=1))
