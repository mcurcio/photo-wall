"""Every page of the console holds to the phone rules (docs/design-language.md, F6 and Phone in §4).

On a lived-in house (lived_in_house.py) at 390 x 844: a page never scrolls sideways, every control is a
44 px target, and axe finds nothing. A page added to `routes` is held to them with no change here.
"""
import os

import pytest
from console_tasks import axe_violations, connect, visit
from lived_in_house import lived_in_server, routes, settings

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

PHONE = {"width": 390, "height": 844}
# A link inside a sentence is as tall as its line (WCAG 2.5.8's inline exception), so it is left out. A
# checkbox or radio is pressed by its label, and a tile's link by the whole tile (its ::after covers it).
# Half a pixel of layout rounding is allowed.
SMALL_TARGETS = """() => {
  const shown = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && e.checkVisibility(); };
  return [...document.querySelectorAll('main :is(button, a[href], select, input, textarea, summary)')]
    .map((e) => [e, getComputedStyle(e, '::after').position === 'absolute' ? e.offsetParent : e.closest('label') ?? e])
    .filter(([e, target]) => shown(e) && (target !== e || getComputedStyle(e).display !== 'inline'))
    .map(([e, target]) => { const r = target.getBoundingClientRect();
      const name = e.getAttribute('aria-label') || e.innerText || e.closest('label')?.innerText || e.type || '';
      return [`${e.tagName.toLowerCase()} "${name.trim().slice(0, 60)}"`, Math.round(r.height * 10) / 10]; })
    .filter(([, height]) => height < 43.5);
}"""
SIDEWAYS = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


class _Reads:
    """The page's requests to Central still unanswered, its changes stream aside (that one never ends)."""

    def __init__(self, page):
        self._page, self._open = page, set()
        page.on("request", lambda request: request.resource_type != "eventsource" and self._open.add(request))
        page.on("requestfinished", lambda request: self._open.discard(request))
        page.on("requestfailed", lambda request: self._open.discard(request))

    def settle(self):
        """Wait until every read is answered and drawn, a read that an answer asks for included."""
        quiet = 0
        while quiet < 12:                       # longer than a page waits before it asks
            self._page.wait_for_timeout(40)     # Playwright hears requests while it waits
            busy = self._open or self._page.locator("main [aria-busy=true]:visible").count()
            quiet = 0 if busy else quiet + 1


def _broken(page) -> list[str]:
    """What the page shown breaks, a line for each: none when it holds to all three."""
    sideways = page.evaluate(SIDEWAYS)
    return ([f"scrolls sideways by {sideways} px"] if sideways > 0 else []) + [
        f"{what} is {height} px high" for what, height in page.evaluate(SMALL_TARGETS)] + [
        f"axe {rule['id']}: {node}" for rule in axe_violations(page) for node in rule["nodes"]]


PARTS = 3      # the pages in shares, so that they run side by side


# The leg's slowest cases (30 to 44 s each): split across its shards (support/shards.py).
@pytest.mark.shard_each_case
@pytest.mark.parametrize("part", range(PARTS))
@pytest.mark.parametrize("trouble", [False, True], ids=["well", "trouble"])
def test_every_page_holds_to_the_phone_rules(page, registry, trouble, part):
    page.set_viewport_size(PHONE)
    broken = []
    with lived_in_server(registry, page, trouble=trouble) as (origin, _house, pis):
        reads = _Reads(page)
        connect(page, origin)
        settings(page, origin)
        for name, route in list(routes(pis).items())[part::PARTS]:
            visit(page, route)
            reads.settle()
            broken += [f"{name}: {line}" for line in _broken(page)]
    assert not broken, "\n".join(broken)
