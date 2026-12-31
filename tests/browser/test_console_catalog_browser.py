"""The console catalog (Storybook), walked: every story, in both colour schemes.

The built catalog (central/console/storybook-static) is served from a loopback listener and its
index.json lists the stories, so a new story is covered with no edit here. Each story in each
scheme must (a) render with no console error, page error or Storybook error overlay, (b) pass
axe-core, and (c) match its baseline screenshot in tests/browser/catalog-baselines: the 800 x 600
view, or the whole page for a story tagged "full-page" (one taller than the view whose state is
below its fold).

Baselines render differently per platform, so they are made, and checked in CI, only in the
pinned Playwright container: `python3 scripts/catalog_baselines.py` rewrites them there
(PHOTO_WALL_CATALOG_UPDATE=1 is the switch it sets). A story with no baseline fails.
"""

import fcntl
import functools
import http.server
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest
from console_tasks import axe_violations
from PIL import Image, ImageChops
from playwright.sync_api import expect

ENABLED = os.environ.get("PHOTO_WALL_BROWSER_TESTS") == "1"
pytestmark = pytest.mark.skipif(
    not ENABLED,
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "central" / "console"
CATALOG = CONSOLE / "storybook-static"
BASELINES = Path(__file__).parent / "catalog-baselines"
SCHEMES = ("dark", "light")
VIEWPORT = {"width": 800, "height": 600}
UPDATE = os.environ.get("PHOTO_WALL_CATALOG_UPDATE") == "1"
UPDATE_COMMAND = "python3 scripts/catalog_baselines.py"
# Where a failing story's screenshot is kept. CI names its evidence mount; Chromium's own temp
# files stay in the container's /tmp (TMPDIR on the bind mount was the one difference from the browser leg, where Chromium ran).
ACTUALS = Path(os.environ.get("PHOTO_WALL_CATALOG_ACTUAL") or tempfile.gettempdir())

# A story that exists to show a thrown error: its console error is the point, and must occur.
THROWS = {"primitives-section--failed": "a served payload that drifted"}

# A pixel differs when any channel moves by more than CHANNEL; a story fails when more than
# DIFFERING of its pixels differ. Antialiasing noise stays under both; a token or layout change
# does not.
CHANNEL = 12
DIFFERING = 0.0005


def _stale():
    index = CATALOG / "index.json"
    if not index.exists():
        return True
    built = index.stat().st_mtime
    sources = [p for folder in ("src", ".storybook") for p in (CONSOLE / folder).rglob("*")
               if p.is_file()]
    return any(p.stat().st_mtime > built for p in sources)


def build_catalog():
    """Reuse storybook-static, or build it when it is missing or older than the console's source.
    CI builds it before the container runs; xdist workers take turns on the lock."""
    lock_path = Path(tempfile.gettempdir()) / "photo-wall-catalog-build.lock"
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if _stale():
            if shutil.which("npm") is None:
                raise RuntimeError("storybook-static is missing or stale and there is no npm: "
                                   "run `npm run build-storybook` in central/console")
            subprocess.run(["npm", "run", "build-storybook"], cwd=CONSOLE, check=True,
                           capture_output=True)
    return json.loads((CATALOG / "index.json").read_text())["entries"]


# Every other tier collects this module only to deselect (`-m "not browser"`) or skip it: one stand-in
# id keeps it collectable there without building the catalog, a Storybook build that held up every
# xdist worker's collection in the unit leg.
UNBUILT = "catalog-not-built"


def stories():
    if not ENABLED:
        return [UNBUILT]
    return sorted(e["id"] for e in build_catalog().values() if e["type"] == "story")


FULL_PAGE_TAG = "full-page"


@functools.cache
def full_page() -> frozenset[str]:
    """The stories screenshot whole: tagged FULL_PAGE_TAG in their story file."""
    return frozenset(e["id"] for e in build_catalog().values()
                     if e["type"] == "story" and FULL_PAGE_TAG in e.get("tags", ()))


@pytest.fixture(scope="session")
def catalog_origin():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(CATALOG))
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


# Every picture a story asks for is drawn before it is looked at, whatever its loading takes: the console's own
# pictures on their way arrived (ui/use-loaded-src.ts `picturesArrived`: a picture swaps in only once it has loaded,
# so until then nothing on the page holds it), then every image on the page loaded and decoded. A lazy image below
# the view is not asked for. Mutation probe: drop this wait and slow HTMLImageElement.decode -> the live map's
# stories (pages-home--*, the Frame page header's picture) are shot without their photo.
# A full-page capture then resizes the page while it captures (Chromium's captureBeyondViewport, to 1 x 1 and back),
# so a layout that follows its own width (WallMap) mounts its tiles anew mid-capture, after this wait: that such a
# picture is drawn at once, never loaded again, is useLoadedSrc's own rule. Mutation probe: start every useLoadedSrc
# from nothing -> pages-home--wont-show is shot without Hall left's photo (CI, 2026-12-13).
PICTURES_DRAWN = """async () => {
  await window.picturesArrived();
  const asked = [...document.querySelectorAll('img, image')].filter(e => !(e instanceof HTMLImageElement
    && e.loading === 'lazy' && e.getBoundingClientRect().top >= window.innerHeight));
  await Promise.all(asked.map(e => e.decode().catch(() => undefined)));
  return true;
}"""


def differing_share(actual, expected):
    if actual.size != expected.size:
        return 1.0
    diff = ImageChops.difference(actual.convert("RGB"), expected.convert("RGB"))
    changed = sum(1 for px in diff.getdata() if max(px) > CHANNEL)
    return changed / (actual.width * actual.height)


# Every story is one case of this test, the leg's whole length: its cases split across the leg's
# shards (support/shards.py).
@pytest.mark.shard_each_case
@pytest.mark.parametrize("scheme", SCHEMES)
@pytest.mark.parametrize("story", stories())
def test_story_renders_clean_passes_axe_and_matches_its_baseline(
        page, catalog_origin, story, scheme):
    problems = []
    page.on("console", lambda m: problems.append(f"console {m.type}: {m.text}")
            if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{catalog_origin}/iframe.html?id={story}&viewMode=story&globals=scheme:{scheme}")
    page.wait_for_selector("body.sb-show-main, body.sb-show-errordisplay")
    assert page.evaluate("document.body.classList.contains('sb-show-errordisplay')") is False, (
        page.inner_text("#error-message") if page.locator("#error-message").count() else "")
    # The scheme decorator sets the attribute while the story renders; the screenshot waits for it.
    page.wait_for_function("scheme => document.documentElement.dataset.scheme === scheme", arg=scheme)
    page.evaluate("document.fonts.ready")
    page.wait_for_function(PICTURES_DRAWN)
    if story in THROWS:
        assert [p for p in problems if THROWS[story] in p], f"{story} no longer throws"
    else:
        assert not problems, problems

    violations = axe_violations(page, "html")
    assert not violations, json.dumps(violations, indent=2)

    shot = Image.open(io.BytesIO(page.screenshot(animations="disabled", caret="hide",
                                                 full_page=story in full_page())))
    baseline = BASELINES / f"{story}.{scheme}.png"
    if UPDATE:
        BASELINES.mkdir(exist_ok=True)
        shot.save(baseline)
        return
    if not baseline.exists():
        actual = ACTUALS / f"{story}.{scheme}.actual.png"     # CI's render, for a new baseline
        shot.save(actual)
        pytest.fail(f"no baseline for {story} ({scheme}): actual saved at {actual}; run {UPDATE_COMMAND}")
    share = differing_share(shot, Image.open(baseline))
    if share > DIFFERING:
        actual = ACTUALS / f"{story}.{scheme}.actual.png"
        shot.save(actual)
        pytest.fail(f"{story} ({scheme}) differs from its baseline in {share:.2%} of pixels "
                    f"(limit {DIFFERING:.2%}); actual saved at {actual}; if the change is "
                    f"intended run {UPDATE_COMMAND}")


def test_dialog_ignores_escape_and_outside_presses_while_busy_and_yields_when_idle(
        page, catalog_origin):
    # The primitive's in-flight rule (ui/dialog.tsx, the rule of ConfirmAction.jsx): the
    # screenshot walk cannot see it, so the Interactive story is driven. Confirm holds the
    # dialog busy for two seconds.
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{catalog_origin}/iframe.html?id=primitives-dialog--interactive&viewMode=story")
    page.wait_for_selector("body.sb-show-main")
    dialog = page.get_by_role("dialog")

    page.get_by_role("button", name="Retire", exact=True).click()
    dialog.wait_for()
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")  # idle: Escape closes it

    page.get_by_role("button", name="Retire", exact=True).click()
    dialog.wait_for()
    page.get_by_role("button", name="Confirm retire").click()
    assert dialog.get_attribute("aria-busy") == "true"
    assert page.get_by_role("button", name="Cancel").is_disabled()
    assert page.evaluate("document.activeElement === document.querySelector('[role=dialog]')")
    page.keyboard.press("Escape")
    page.mouse.click(5, 5)  # the backdrop
    page.wait_for_timeout(300)
    assert dialog.is_visible(), "Escape or an outside press closed a busy dialog"
    dialog.wait_for(state="hidden", timeout=5000)  # the request ends: it closes itself


def test_media_grid_draws_each_photo_at_its_own_ratio(page, catalog_origin):
    # MediaGrid (follow-ups D1): justified rows at each photo's ratio, never square crops. The
    # story's alt texts end with the photo's ratio ("…, 16:9"). Mutation probe: give each tile
    # `aspect-square` again -> the 9:16 and 4:1 tiles fail.
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{catalog_origin}/iframe.html?id=patterns-mediagrid--default&viewMode=story")
    page.wait_for_selector("body.sb-show-main")
    images = page.get_by_role("list", name="Photos in the pool").get_by_role("img")
    shapes = images.evaluate_all(
        "els => els.map(e => { const r = e.getBoundingClientRect(); return [e.alt, r.width, r.height]; })")
    assert len(shapes) == 9
    for alt, width, height in shapes:
        w, h = (int(n) for n in alt.rsplit(", ", 1)[1].split(":"))
        assert abs(width / height - w / h) / (w / h) < 0.05, (alt, width, height)


# The words of each action beside a title or a line, in the stories that draw one at phone width
# (384 px) under a container that lets text wrap anywhere, as the legacy regions do.
WHOLE_ACTIONS = {
    "primitives-split--long-title-phone": ("More", "Show ›"),
    "primitives-split--narrow": ("Show ›",),
    "patterns-mediacard--long-title-phone": ("More",),
    "patterns-fitboard--line-phone": ("Show ›",),
}


@pytest.mark.parametrize("story", sorted(WHOLE_ACTIONS))
def test_an_action_beside_a_long_title_never_breaks_inside_a_word_at_phone_width(page, catalog_origin, story):
    # ui/split.tsx (design fix round 4): an action in a strip or a card header never shrinks and
    # never breaks mid-word ("Sho / w ›", "Mor / e" on the phone shots); when the line is too
    # narrow it moves to a row of its own. Mutation probes: Split as the old layout (no wrap, no
    # basis, an unguarded action) -> "Show ›" breaks onto two lines in three stories; no
    # `flex-wrap` alone -> Narrow's action stays beside its words.
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{catalog_origin}/iframe.html?id={story}&viewMode=story")
    page.wait_for_selector("body.sb-show-main")
    page.evaluate("document.fonts.ready")
    lines = page.evaluate(
        """words => [...document.querySelectorAll('#storybook-root *')]
            .filter(e => e.children.length === 0 && words.includes(e.textContent.trim()))
            .map(e => { const r = document.createRange(); r.selectNodeContents(e);
                        const tops = new Set([...r.getClientRects()].map(b => Math.round(b.top)));
                        return [e.textContent.trim(), tops.size]; })""",
        list(WHOLE_ACTIONS[story]))
    assert sorted({word for word, _ in lines}) == sorted(WHOLE_ACTIONS[story]), lines
    assert all(count == 1 for _, count in lines), lines
    if story == "primitives-split--narrow":
        # Too narrow for both: the action sits on its own row, under the line's words.
        below = page.evaluate(
            """() => { const action = [...document.querySelectorAll('#storybook-root span')]
                         .find(e => e.textContent.trim() === 'Show ›');
                       const words = [...document.querySelectorAll('#storybook-root span')]
                         .find(e => e.textContent.startsWith('Fits'));
                       return action.getBoundingClientRect().top >= words.getBoundingClientRect().bottom - 1; }""")
        assert below


def _status_rows(page, catalog_origin, story, width):
    page.set_viewport_size({"width": width, "height": 600})
    page.goto(f"{catalog_origin}/iframe.html?id=patterns-statusrows--{story}&viewMode=story")
    page.wait_for_selector("body.sb-show-main")
    return page.get_by_role("list", name="Frames", exact=True).get_by_role("listitem")


def test_a_status_row_that_leaves_with_the_focus_hands_it_to_the_heading_then_to_the_host(page, catalog_origin):
    # StatusRows (decision 0038, N3): its rows leave by themselves, when a Frame shows again.
    # Mutation probe: no effect on `rows` -> the focus falls to the page's body, fails.
    rows = _status_rows(page, catalog_origin, "interactive", 800)
    leave = page.get_by_role("button", name="The first one leaves", exact=True)
    focused = "() => document.activeElement.textContent"
    rows.first.get_by_role("link").last.focus()
    leave.evaluate("button => button.click()")      # no press: the focus stays in the row
    page.wait_for_function("() => document.activeElement.textContent === 'Frames'")
    # A row without the focus leaves it where it is.
    rows.last.get_by_role("link").first.focus()
    leave.evaluate("button => button.click()")
    assert rows.count() == 1 and page.evaluate(focused) == "Stairs"
    leave.evaluate("button => button.click()")
    page.wait_for_function("() => document.activeElement.textContent === 'Nothing needs a look'")
    assert page.get_by_role("region", name="Frames", exact=True).count() == 0


@pytest.mark.parametrize("story", ["three-words", "long-name", "wont-show"])
def test_a_status_rows_way_on_is_a_thumb_high_and_never_off_a_narrow_phone(page, catalog_origin, story):
    rows = _status_rows(page, catalog_origin, story, 320)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for row in rows.all():
        way = row.get_by_role("link").last
        assert way.bounding_box()["height"] >= 44
        assert row.get_by_role("link").first.bounding_box()["height"] >= 44


def test_the_lights_that_reach_a_frame_are_ticked_by_their_whole_row(page, catalog_origin):
    """Mutation probe: hand CheckList a set it does not change -> a tick does nothing."""
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{catalog_origin}/iframe.html?id=domain-sittingstep--which-lights&viewMode=story")
    lights = page.get_by_role("group", name="Lights that reach this Frame", exact=True)
    lamp, sofa = (lights.get_by_role("checkbox", name=name, exact=True) for name in ("Reading lamp", "Sofa lamp (on now)"))
    expect(sofa).to_be_checked()
    expect(lamp).not_to_be_checked()
    lights.get_by_text("Reading lamp", exact=True).click()
    lights.get_by_text("Sofa lamp (on now)", exact=True).click()
    expect(lamp).to_be_checked()
    expect(sofa).not_to_be_checked()
