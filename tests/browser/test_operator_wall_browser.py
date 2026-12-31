"""Behavioral browser checks for the redesigned wall plan at /console (Bead 1).

Reuses the existing operator browser harness (real Chromium against the
production create_app on an ephemeral loopback listener, the disposable-schema
`registry` fixture, and the autouse `page_errors` guard). Frames are seeded
directly through the registry (as the `installation` fixture does) so the console
renders real inventory geometry: where each Frame hangs, and its size on the wall from
its Position box and its Display's own size (frame box run fb-14), or a dashed outline
labelled "size not known yet" when that is not known.

Every assertion is BEHAVIORAL — role/text/visible state — and locates frames by
identity/label, NEVER by SVG coordinates or DOM structure (design §1c).
"""

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from console_tasks import (
    connect,
    current_hash,
    edit_layout,
    frame_heading,
    frame_name,
    visible_page,
)
from operator_harness import (
    operator_server,
    pause_page_clock,
    read_again,
    report_readiness,
    sign_in,
    tile_health,
)
from playwright.sync_api import expect
from support.console_words import SCENE as SCENE_WORDS
from support.console_words import SCHEDULE
from support.devices import node_of
from support.frames import frame_create
from support.house_time import window_program
from test_display_identity import MODE, SERIAL_DISPLAY, _bind, enroll_pi
from test_display_identity import _report as _recorded
from test_registry import enroll

from central.runtime import Child, Contribution, Scene
from central.runtime_store import RuntimeStore
from contracts.node_output import OutputReport, encode_output_report

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

PLACED = "placed-frame"
ORIGIN = "legacy-origin"
OTHER_SURFACE = "window-frame"


def _seed(registry):
    # A placed frame with distinct geometry on surface "wall".
    registry.create_frame(frame_create(PLACED, x_mm=100, y_mm=100), by="console")
    # A legacy origin-stacked frame (no distinct position) -> Unplaced tray.
    registry.create_frame(frame_create(ORIGIN, x_mm=0, y_mm=0), by="console")
    # A placed frame on a second surface (sorts after "wall", so "wall" stays the
    # default) to prove the Surface filter re-renders the plan.
    registry.create_frame(frame_create(OTHER_SURFACE, surface_id="window", x_mm=50, y_mm=50), by="console")


def test_wall_plan_places_frames_and_unplaced_tray_holds_origin_frame(page, registry):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")

        # The placed frame renders ON THE PLAN (default Surface "wall"), located
        # by its accessible identity label, not by coordinates.
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_be_visible()

        # The origin-stacked legacy frame is PRESENT IN THE UNPLACED TRAY by
        # identity -- not drawn at the origin on the plan.
        tray = page.get_by_role("group", name="Unplaced frames")
        expect(tray.get_by_role("button", name=ORIGIN, exact=True)).to_be_visible()
        # It is not drawn on the plan.
        expect(page.get_by_role("button", name=f"Frame {ORIGIN}", exact=True)).to_have_count(0)


# Bead 2 -- now-showing join + frame health + honesty. A frame that a live Run
# targets vs a frame whose bound output reported no display at Player start.
SHOWING = "showing-frame"
OFFLINE = "offline-frame"
SCENE = "lobby-scene"


def _seed_now_showing(registry):
    """Seed two placed frames on "wall": one on a connected output that a live Run
    targets, one on a disconnected output. Returns nothing; drives real registry +
    RuntimeStore state so the console joins against genuine /inventory + /runtime.
    """
    # A player reporting two connected outputs, then re-enrolling (same serial)
    # reporting only HDMI-A-1 -- HDMI-A-2 is left connected=false by the registry
    # (registry.py:135), giving a real disconnected output to bind to.
    identity, key, request = enroll(registry, count=2)
    enroll(registry, key=key, device_id=request.device_id, count=1)
    player_id = identity["player_id"]

    registry.create_frame(frame_create(SHOWING, x_mm=100, y_mm=100), by="console")
    registry.create_frame(frame_create(OFFLINE, x_mm=600, y_mm=100), by="console")
    # Compound-key bindings: same player, different outputs. frameHealth() must
    # resolve each frame to its OWN (player_id, output_id) port.
    registry.bind(SHOWING, node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    registry.bind(OFFLINE, node_of(registry, player_id), "HDMI-A-2", expected_generation=0, by="console")

    # A looping Scene targeting frame:SHOWING, activated at the current (frozen)
    # clock so the projected RunView is in body phase and visible[] carries the
    # string target "frame:<id>" the console joins on.
    store = RuntimeStore(registry.db, registry.clock)
    store.command("set_scene", Scene(
        scene_id=SCENE, loop=True, cycle_seconds=30,
        contributions=(Contribution(target="frame:" + SHOWING,
                                     source_refs=("lobby-photos:1",)),)), by="console")
    store.command("activate", SCENE, "lobby-activation", registry.clock.utc(), by="console")
    # Returned for callers (Bead 3 Inspector) that assert the bound Player id;
    # the Bead 2 tile tests ignore the return.
    return player_id


DIRECT_PLANNED = (f"On top: {SCENE} · started directly, by Show now or the API (Central's Runs; "
                  "media not checked; the Panel is not observed)")
NOTHING_PLANNED = ("On top: nothing · no Run puts a layer on this Frame now (Central's Runs; the "
                   "Panel is not observed)")


def test_tile_shows_the_planned_fact_frame_health_and_never_claims_live(page, registry):
    player_id = _seed_now_showing(registry)
    # The Player is heard, so each tile's health reaches its Panel/calibration rows.
    report_readiness(registry, player_id)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")

        # The frame a live Run targets shows its `planned` fact (console DDD §35) -- the
        # scene_id joined by the STRING "frame:<id>", who started its Run, and that media
        # was not checked -- located by frame identity (its status group), not by
        # coordinates. "Ending (outro)" shows only in the outro phase.
        showing = page.get_by_role("group", name=f"Frame {SHOWING} status", exact=True)
        expect(showing).to_contain_text(DIRECT_PLANNED)
        expect(showing.get_by_role("img", name=DIRECT_PLANNED, exact=True)).to_have_count(1)
        expect(showing).not_to_contain_text("Ending (outro)")
        # Its Position was never checked: setup, in Central's words (decision 0036, row 1).
        expect(tile_health(page, SHOWING)).to_have_text("Check its Position")
        expect(tile_health(page, SHOWING)).to_have_accessible_name("Check its Position")

        # The second frame shares the Player and resolves to its own port and its own status
        # (compound-key join). Its bound output reported no display at the last enrollment; since
        # decision 0036 the tile says Central's status, whose table has no row for that, so it too
        # reads its setup step.
        offline = page.get_by_role("group", name=f"Frame {OFFLINE} status", exact=True)
        expect(tile_health(page, OFFLINE)).to_have_text("Check its Position")
        expect(offline).to_contain_text(NOTHING_PLANNED)
        expect(showing).not_to_contain_text(NOTHING_PLANNED)

        # Honesty (design §6a): the surface asserts intent, never confirmed
        # playback -- the literal "LIVE" appears nowhere on the console.
        expect(page.get_by_text(re.compile("LIVE"))).to_have_count(0)


def test_clicking_a_frame_opens_its_page_at_overview_with_hardware_and_position(page, registry):
    # Reuse the Bead 2 seeding: a placed frame bound to a connected output that a
    # live Run targets. `player_id` is the Player the frame is bound to.
    player_id = _seed_now_showing(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")

        # One click on the frame on the plan (by identity) opens its page at Overview.
        page.get_by_role("button", name=f"Frame {SHOWING}", exact=True).click()
        expect(frame_heading(page, frame_name(registry, SHOWING))).to_be_visible()
        inspector = visible_page(page)

        # The six tabs, Overview first.
        expect(inspector.get_by_role("tab")).to_have_text(["Overview", "Position", "Lighting", "Picture", "Power", "Hardware"])
        expect(inspector.get_by_role("tab", name="Overview", exact=True)).to_have_attribute(
            "aria-selected", "true")
        assert current_hash(page) == f"#/wall/frames/{SHOWING}/overview"

        # Hardware: the bound Player and Output, read through the frame's FrameInventory row.
        inspector.get_by_role("tab", name="Hardware", exact=True).click()
        expect(inspector).to_contain_text("HDMI 1")
        inspector.get_by_role("region", name="Node and HDMI port", exact=True).get_by_role(
            "button", name="Details", exact=True).click()
        expect(inspector).to_contain_text(player_id)

        # Overview: the planned fact (the scene_id joined by the STRING "frame:<id>") plus
        # the precedence-ranked "why" -- the frame's contributions ranked by (priority,
        # root_order, admission_order).
        inspector.get_by_role("tab", name="Overview", exact=True).click()
        expect(inspector).to_contain_text(f"Photo Wall is sending the Scene “{SCENE}” to this Frame.")
        inspector.get_by_role("region", name="Now", exact=True).get_by_role(
            "button", name="Details", exact=True).click()
        expect(inspector).to_contain_text(DIRECT_PLANNED)
        why = inspector.get_by_role("list", name="Why")
        expect(why).to_contain_text(SCENE)
        expect(why).to_contain_text("priority")

        # Honesty (design §6a): the Frame page asserts intent, never confirmed
        # playback -- "LIVE" appears nowhere.
        expect(page.get_by_text(re.compile("LIVE"))).to_have_count(0)


def test_an_unbound_frames_planned_fact_says_central_sends_it_no_layers(page, registry):
    """A Run on top of an unbound Frame is still Central's Runs, but the Planner gives an
    unbound Frame no layers (central/planner.py), so the basis says so, on the tile and on
    the Frame page's Overview (console DDD §35)."""
    registry.create_frame(frame_create("spare-frame", x_mm=100, y_mm=100), by="console")
    store = RuntimeStore(registry.db, registry.clock)
    store.command("set_scene", Scene(
        scene_id=SCENE, loop=True, cycle_seconds=30,
        contributions=(Contribution(target="frame:spare-frame", source_refs=("lobby-photos:1",)),)), by="console")
    store.command("activate", SCENE, "spare-activation", registry.clock.utc(), by="console")
    planned = (f"On top: {SCENE} · started directly, by Show now or the API (Central's Runs; "
               "this Frame is unbound, so Central sends it no layers; the Panel is not observed)")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        expect(page.get_by_role("group", name="Frame spare-frame status", exact=True)).to_contain_text(planned)
        page.get_by_role("button", name="Frame spare-frame", exact=True).click()
        expect(frame_heading(page, frame_name(registry, "spare-frame"))).to_be_visible()
        inspector = visible_page(page)
        expect(inspector).to_contain_text("No Node feeds this Frame yet, so Photo Wall sends it nothing.")
        inspector.get_by_role("region", name="Now", exact=True).get_by_role(
            "button", name="Details", exact=True).click()
        expect(inspector).to_contain_text(planned)
        expect(inspector).not_to_contain_text("media not checked")


def test_the_frame_page_guides_content_authoring_from_its_frame(page, registry):
    registry.create_frame(frame_create("new-frame", name="Over the sofa", x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        page.get_by_role("button", name="Frame Over the sofa", exact=True).click()
        inspector = visible_page(page)
        # A plain tile click opens Overview, with no tab to pick.
        expect(inspector.get_by_role("tab", name="Overview", exact=True)).to_have_attribute(
            "aria-selected", "true")

        expect(inspector).to_contain_text("No Node feeds this Frame yet, so Photo Wall sends it nothing.")
        inspector.get_by_role("region", name="Now", exact=True).get_by_role(
            "button", name="Details", exact=True).click()
        expect(inspector).to_contain_text(NOTHING_PLANNED)
        # The Frame by its name, as its page heading shows it, never its id.
        name = page.get_by_role("heading", level=1).inner_text()
        assert name == "Over the sofa"
        expect(inspector).to_contain_text(f"{name} starts selected on its Frames step")
        expect(inspector).to_contain_text(SCENE_WORDS["choose"])
        inspector.get_by_role("link", name="Make a Scene", exact=True).click()

        expect(page.get_by_role(
            "heading", level=1, name="Scenes", exact=True)).to_be_visible()
        expect(page.get_by_role(
            "heading", name="What kind of Scene?", exact=True)).to_be_visible()
        assert page.evaluate("window.location.hash") == "#/scenes/new/kind?target=new-frame"


def test_surface_filter_switches_the_plan(page, registry):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")

        # Default Surface "wall" shows its placed frame.
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_be_visible()

        # Switching the Surface filter re-renders the plan with the other Surface.
        page.get_by_role("combobox", name="Wall", exact=True).select_option("window")
        expect(page.get_by_role("button", name=f"Frame {OTHER_SURFACE}", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_have_count(0)


# Bead 10 -- S-place: click- or drag-to-place (POST) + drag-to-move (PATCH). Assertions are
# behavioral OUTCOMES: the STORED placement read back from registry.inventory()
# (mm values), tray membership, and on-plan identity -- NEVER rendered SVG pixel
# coordinates (design §1c). The px->mm scale MUST match projection.js
# pointToPlacement (WALL_SPAN_MM / viewport.width = 4000 / 960).
SCALE = 4000 / 960
TOL = 40  # mm; absorbs sub-pixel drag rounding + Math.round in pointToPlacement.


def _plan_svg(page):
    return page.get_by_role("group", name="Wall plan for surface wall", exact=True).locator("svg")


def _plan_box(page):
    """Grow the viewport tall enough that the whole plan SVG is on-screen (its
    height exceeds the default 720px viewport, and a mouse drag off the bottom edge
    does not register), then return its box. No scrolling — box coords and the
    handler's getBoundingClientRect stay in one stable, fully-visible frame."""
    svg = _plan_svg(page)
    svg.wait_for(state="visible")
    page.set_viewport_size({"width": 1280, "height": 1600})
    # A settle read: the resize reflows layout; wait for the box to stop changing.
    box = svg.bounding_box()
    for _ in range(20):
        time.sleep(0.05)
        nxt = svg.bounding_box()
        if nxt == box:
            return box
        box = nxt
    return box


def _drag(page, box, fx0, fy0, fx1, fy1):
    """Drag on the plan SVG from one fractional point of its box to another.

    Playwright mouse coords and the element box are both viewport-relative, and
    the handler maps client px -> viewBox px linearly (the SVG preserves its
    viewBox aspect: `width:100%; height:auto`), so viewBox_x == fraction * 960.
    """
    page.mouse.move(box["x"] + fx0 * box["width"], box["y"] + fy0 * box["height"])
    page.mouse.down()
    page.mouse.move(box["x"] + fx1 * box["width"], box["y"] + fy1 * box["height"], steps=8)
    page.mouse.up()


def _wait_for(predicate, timeout=5.0):
    """Poll `predicate` until it returns a truthy value or the timeout elapses."""
    deadline = time.time() + timeout
    value = predicate()
    while not value and time.time() < deadline:
        time.sleep(0.1)
        value = predicate()
    assert value, "condition not met within timeout"
    return value


def _seed_empty_wall(registry):
    """A "wall" Surface whose only frame is origin-stacked (routed to the tray),
    so the plan canvas is EMPTY yet the Surface exists to place onto."""
    registry.create_frame(frame_create("origin-seed", x_mm=0, y_mm=0), by="console")


def test_first_frame_can_be_drawn_when_installation_has_no_frames(page, registry):
    assert not registry.inventory().frames
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        expect(page.get_by_text("Click or drag on this plan to place a Frame")).to_be_visible()
        _drag(page, _plan_box(page), 0.30, 0.30, 0.60, 0.50)
        form = page.get_by_role("form", name="New frame")
        expect(form).to_be_visible()
        form.get_by_label("Frame id", exact=True).fill("first-frame")
        form.get_by_role("button", name="Create frame", exact=True).click()
        expect(page.get_by_role("button", name=re.compile(r"^Frame \d+$"))
               ).to_be_visible()
        assert {frame.id for frame in registry.inventory().frames} == {"first-frame"}


def test_first_run_guidance_has_no_dismiss_and_opens_edit_layout(page, registry):
    # With no Frames Home leads to the Wall (decision 0036), whose own face is the first step
    # (console DDD §48, §61): the Guidance banner, with no Dismiss.
    assert not registry.inventory().frames
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        page.get_by_role("main").get_by_role("link", name="Add your first Frame on the Wall", exact=True).click()
        guidance = page.get_by_role("note", name="Getting started")
        expect(guidance).to_be_visible()
        assert current_hash(page) == "#/wall"
        expect(guidance.get_by_role("button")).to_have_text(["Add first frame"])
        expect(page.get_by_role("button", name="Dismiss guidance")).to_have_count(0)
        guidance.get_by_role("button", name="Add first frame", exact=True).click()

        # Add first frame opens Edit layout, where the first Frame is drawn.
        expect(page.get_by_role("group", name="Editing layout", exact=True)).to_be_visible()
        assert current_hash(page) == "#/wall/layout"
        expect(page.get_by_text("Click or drag on this plan to place a Frame")).to_be_visible()
        expect(page.get_by_role("button", name="Add a Frame by its position", exact=True)
               ).to_be_enabled()


def test_drag_create_posts_frame_with_scaled_placement(page, registry):
    _seed_empty_wall(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        box = _plan_box(page)
        before = {frame.id for frame in registry.inventory().frames}

        # Drag across the middle of the empty canvas: the new Frame hangs at the drag's
        # top-left. The form asks no size or shape (they come from its Display).
        _drag(page, box, 0.30, 0.30, 0.60, 0.50)
        form = page.get_by_role("form", name="New frame")
        for asked in ("Frame width (mm)", "Frame height (mm)", "Pixel width (px)", "Diagonal (inches)"):
            expect(form.get_by_label(asked)).to_have_count(0)
        expect(form.get_by_label("Shows videos")).to_be_checked()
        page.get_by_label("Frame id", exact=True).fill("lobby-left")
        page.get_by_role("button", name="Create frame", exact=True).click()
        # The form closes on a successful POST -> the row exists server-side.
        expect(page.get_by_role("button", name="Create frame", exact=True)).to_have_count(0)

        created = [frame for frame in registry.inventory().frames if frame.id not in before]
        assert len(created) == 1
        frame = created[0]
        # The operator's readable id is the stored id (slice 2 §8).
        assert frame.id == "lobby-left"
        # STORED placement is the drag's top-left under the px->mm scale:
        # start viewBox (0.30*960, 0.30*600).
        assert abs(frame.x_mm - 0.30 * 960 * SCALE) <= TOL       # ~1200
        assert abs(frame.y_mm - 0.30 * 600 * SCALE) <= TOL       # ~750
        # It fills its screen and shows videos; its size is not known until a Display states one.
        assert (frame.video, frame.calibration.fit.width, frame.calibration.fit.height) == (True, 1, 1)
        assert frame.size_mm is None

        # And it renders on the plan by identity (not in the tray), as the dashed outline.
        tile = page.get_by_role("button", name=frame.name, exact=True)
        expect(tile).to_be_visible()
        expect(page.get_by_role("group", name=f"{frame.name} status", exact=True)).to_contain_text("size not known yet")


def test_a_frame_id_with_a_colon_is_refused_before_any_request(page, registry):
    _seed_empty_wall(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        posts = []
        page.on("request", lambda request: posts.append(request.url)
                if request.method == "POST" and request.url.endswith("/v1/operator/frames")
                else None)
        _drag(page, _plan_box(page), 0.30, 0.30, 0.60, 0.50)
        field = page.get_by_label("Frame id", exact=True)
        field.fill("lobby:left")
        # Checked as you type: the rule is stated against the field.
        expect(field).to_have_attribute("aria-invalid", "true")
        expect(field).to_have_accessible_description(re.compile(r"^Not usable\."))
        page.get_by_role("button", name="Create frame", exact=True).click()
        expect(page.get_by_role("form", name="New frame").get_by_role("alert")
               ).to_contain_text("up to 96")
        page.wait_for_timeout(300)
        assert posts == []
        assert {frame.id for frame in registry.inventory().frames} == {"origin-seed"}


def test_a_taken_frame_id_says_so(page, registry):
    _seed_empty_wall(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        _drag(page, _plan_box(page), 0.30, 0.30, 0.60, 0.50)
        page.get_by_label("Frame id", exact=True).fill("origin-seed")
        page.get_by_role("button", name="Create frame", exact=True).click()
        expect(page.get_by_role("form", name="New frame").get_by_role("alert")
               ).to_have_text("A Frame with the id origin-seed already exists.")


def test_drag_created_frame_never_lands_in_unplaced_tray(page, registry):
    _seed_empty_wall(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        box = _plan_box(page)
        before = {frame.id for frame in registry.inventory().frames}

        # Drag DOWN-TO the plan ORIGIN corner so the new Frame's top-left is viewBox
        # (0,0) -> raw mm (0,0). (Pressing starts at a safe interior point and
        # releases at the corner; pointer capture keeps the events on the SVG.) The
        # non-origin nudge (errata: isUnplaced heuristic) must push it off (0,0) so
        # it is DRAWN, not routed into the Unplaced tray.
        _drag(page, box, 0.40, 0.40, 0.0, 0.0)
        page.get_by_label("Frame id", exact=True).fill("corner.1")
        page.get_by_role("button", name="Create frame", exact=True).click()
        expect(page.get_by_role("button", name="Create frame", exact=True)).to_have_count(0)

        created = [frame for frame in registry.inventory().frames if frame.id not in before]
        assert len(created) == 1
        frame = created[0]
        assert frame.id == "corner.1"
        # Never the exact origin -> never mis-routed to the tray.
        assert (frame.x_mm, frame.y_mm) != (0, 0)
        assert frame.x_mm >= 1

        # It renders on the plan and is absent from the Unplaced tray.
        expect(page.get_by_role("button", name=frame.name, exact=True)).to_be_visible()
        tray = page.get_by_role("group", name="Unplaced frames")
        expect(tray.get_by_role("button", name=frame.id, exact=True)).to_have_count(0)


def test_measured_create_and_numeric_reposition(page, registry):
    _seed_empty_wall(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        page.get_by_role("button", name="Add a Frame by its position", exact=True).click()
        form = page.get_by_role("form", name="New frame")
        form.get_by_label("Frame id", exact=True).fill("measured-frame")
        form.get_by_label("X position (mm)").fill("125")
        form.get_by_label("Y position (mm)").fill("75")
        form.get_by_label("Shows videos").uncheck()
        form.get_by_role("button", name="Create frame", exact=True).click()
        expect(page.get_by_role("button", name=re.compile(r"^Frame \d+$"))).to_be_visible()   # Central names it
        created = next(frame for frame in registry.inventory().frames if frame.id == "measured-frame")
        assert (created.x_mm, created.y_mm, created.video) == (125, 75, False)

        page.get_by_role("button", name=frame_name(registry, "measured-frame"), exact=True).click()
        page.get_by_role("button", name=f"Edit placement for {created.name}", exact=True).click()
        form = page.get_by_role("form", name=f"Place frame {created.name}")
        form.get_by_label("X position (mm)").fill("850")
        form.get_by_label("Y position (mm)").fill("260")
        expect(form.get_by_label("Shows videos")).to_have_count(0)   # a move moves only where it hangs
        form.get_by_role("button", name="Save placement", exact=True).click()
        def _repositioned():
            frame = next(f for f in registry.inventory().frames if f.id == "measured-frame")
            return frame if (frame.x_mm, frame.y_mm) == (850, 260) else None

        _wait_for(_repositioned)


def test_drag_move_existing_frame_patches_placement(page, registry):
    registry.create_frame(frame_create(PLACED, x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_be_visible()
        box = _plan_box(page)

        # The single placed frame (unbound: the 500 x 300 mm outline) fits the viewport at rect
        # x:0..960, y:0..576. Press inside it (viewBox ~180,300) and drag right to viewBox ~540,300;
        # the frame is REPOSITIONED (PATCH, LWW) and corrects on the next snapshot.
        _drag(page, box, 180 / 960, 300 / 600, 540 / 960, 300 / 600)

        def _moved():
            frame = next(f for f in registry.inventory().frames if f.id == PLACED)
            return frame if frame.x_mm != 100 else None

        frame = _wait_for(_moved)
        # Repositioned to the right (delta 360 viewBox px -> ~1500 mm); a move sends no size.
        assert abs(frame.x_mm - 360 * SCALE) <= TOL  # ~1500
        assert frame.size_mm is None
        # It still renders on the plan by identity.
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_be_visible()


def test_a_drag_across_a_poll_ends_in_the_dragged_placement(page, registry):
    """Pass 2 §7: the 5 s poll replaces Plane A mid-drag, and the drag (a ref plus local
    state in Plan) survives it -- the release lands where the operator dragged to."""
    registry.create_frame(frame_create(PLACED, x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        connect(page, origin, "wall")
        edit_layout(page)
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_be_visible()
        box = _plan_box(page)

        page.mouse.move(box["x"] + 180 / 960 * box["width"], box["y"] + 300 / 600 * box["height"])
        page.mouse.down()
        page.mouse.move(box["x"] + 360 / 960 * box["width"], box["y"] + 300 / 600 * box["height"],
                        steps=4)
        # A poll lands mid-drag.
        with page.expect_response("**/v1/operator/snapshot"):
            page.clock.run_for(5000)
        page.wait_for_timeout(200)
        page.mouse.move(box["x"] + 540 / 960 * box["width"], box["y"] + 300 / 600 * box["height"],
                        steps=4)
        page.mouse.up()

        def _moved():
            frame = next(f for f in registry.inventory().frames if f.id == PLACED)
            return frame if frame.x_mm != 100 else None

        frame = _wait_for(_moved)
        assert abs(frame.x_mm - 360 * SCALE) <= TOL


# Bead 11 -- S-remove: DELETE (guarded 409 -> distinctive operator guidance) + drag
# a tray (origin-stacked) frame onto the plan (PATCH -> distinct geometry -> leaves
# the tray). Assertions are behavioral OUTCOMES: server-side identity via
# registry.inventory(), on-plan/in-tray identity by role/label, and the DISTINCTIVE
# guard wording (design §9a) -- never SVG pixel coordinates or a generic substring.
CLEAR = "clear-frame"
BOUND = "bound-frame"


def _plan(page):
    return page.get_by_role("group", name="Wall plan for surface wall", exact=True)


def _confirm_delete(page):
    """The delete confirmation (slice 2 §7): a plain Confirm naming the frame."""
    page.get_by_role("dialog").get_by_role("button", name="Confirm delete", exact=True).click()


def _seed_bound(registry):
    """A placed frame bound to a connected output, with NO live Run -- so DELETE
    passes the runtime guard and is refused by the binding guard (frame_bound)."""
    identity, _key, _request = enroll(registry, count=1)
    player_id = identity["player_id"]
    registry.create_frame(frame_create(BOUND, x_mm=100, y_mm=100), by="console")
    registry.bind(BOUND, node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    return player_id


def test_delete_clear_frame_removes_it_from_the_plan(page, registry):
    registry.create_frame(frame_create(CLEAR, x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        # Select the clear frame on the plan, then delete it via its control.
        page.get_by_role("button", name=f"Frame {CLEAR}", exact=True).click()
        page.get_by_role("button", name=f"Delete frame {CLEAR}", exact=True).click()
        expect(page.get_by_role("dialog")).to_contain_text(
            "No saved Scenes reference this Frame in this snapshot")
        _confirm_delete(page)

        # Gone by identity from the plan AND from server inventory (real removal).
        expect(page.get_by_role("button", name=f"Frame {CLEAR}", exact=True)).to_have_count(0)
        _wait_for(lambda: all(f.id != CLEAR for f in registry.inventory().frames))
        # The dialog closed, the plan region holds focus, and a status line says so. (The
        # wall's last frame is gone, so the region now names no surface.)
        plan = page.get_by_role("group", name=re.compile(r"^Wall plan for surface"))
        expect(page.get_by_role("dialog")).to_have_count(0)
        expect(plan).to_be_focused()
        expect(plan.get_by_role("status")).to_have_text(f"Frame {CLEAR} deleted.")


def test_delete_frame_lists_stored_scene_roots_and_the_schedules_playing_them(page, registry):
    """The confirmation and the refusal name the Schedules playing those Scenes by their names."""
    registry.create_frame(frame_create(CLEAR, x_mm=100, y_mm=100), by="console")
    store = RuntimeStore(registry.db, registry.clock)
    store.command("set_scene", Scene(scene_id="nested-gallery", children=(Child(scene=Scene(
        scene_id="inline", contributions=(Contribution(
            target="frame:" + CLEAR, kind="black"),))),)), by="console")
    store.command_current("create_program", window_program("morning-show", "nested-gallery", 1080, 1140, name="Morning show"), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        page.get_by_role("button", name=f"Frame {CLEAR}", exact=True).click()
        page.get_by_role("button", name=f"Delete frame {CLEAR}", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("Saved Scenes targeting this Frame must be edited or removed")
        expect(dialog.get_by_text("nested-gallery", exact=True)).to_be_visible()
        expect(dialog).to_contain_text(SCHEDULE["dependents"])
        expect(dialog.get_by_text("Morning show", exact=True)).to_be_visible()
        expect(dialog).to_contain_text("Central checks references again when you confirm")
        _confirm_delete(page)
        alert = _plan(page).get_by_role("alert")
        expect(alert).to_contain_text("saved Scenes: nested-gallery")
        expect(alert).to_contain_text(f"{SCHEDULE['referenced']}: Morning show")
        assert any(frame.id == CLEAR for frame in registry.inventory().frames)


def test_delete_frame_referenced_refusal_gives_refresh_and_edit_guidance(page, registry):
    registry.create_frame(frame_create(CLEAR, x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        page.route(f"**/v1/operator/frames/{CLEAR}", lambda route: route.fulfill(
            status=409, content_type="application/json",
            body='{"error":"frame_referenced","scene_ids":["new-scene"],'
                 '"program_ids":["new-program"],'
                 '"queued_activation_ids":["queued-show"]}'))
        page.get_by_role("button", name=f"Frame {CLEAR}", exact=True).click()
        page.get_by_role("button", name=f"Delete frame {CLEAR}", exact=True).click()
        _confirm_delete(page)
        alert = _plan(page).get_by_role("alert")
        expect(alert).to_contain_text("saved Scenes: new-scene")
        expect(alert).to_contain_text(f"{SCHEDULE['referenced']}: new-program")   # not served: its id
        expect(alert).to_contain_text("queued activations: queued-show")
        expect(alert).to_contain_text("Edit or remove the saved Scenes")
        expect(alert).to_contain_text(SCHEDULE["editOrRemove"])
        expect(alert).to_contain_text("retry after Central resolves them")
        assert any(frame.id == CLEAR for frame in registry.inventory().frames)


def test_delete_frame_queue_only_refusal_does_not_suggest_editing_scenes(page, registry):
    registry.create_frame(frame_create(CLEAR, x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        page.route(f"**/v1/operator/frames/{CLEAR}", lambda route: route.fulfill(
            status=409, content_type="application/json",
            body='{"error":"frame_referenced","scene_ids":[],"program_ids":[],'
                 '"queued_activation_ids":["queued-only"]}'))
        page.get_by_role("button", name=f"Frame {CLEAR}", exact=True).click()
        page.get_by_role("button", name=f"Delete frame {CLEAR}", exact=True).click()
        _confirm_delete(page)
        alert = _plan(page).get_by_role("alert")
        expect(alert).to_contain_text("queued activations: queued-only")
        expect(alert).to_contain_text("retry after Central resolves them")
        expect(alert).not_to_contain_text("Edit or remove")
        assert any(frame.id == CLEAR for frame in registry.inventory().frames)


def test_delete_bound_frame_shows_unbind_guidance(page, registry):
    _seed_bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        page.get_by_role("button", name=f"Frame {BOUND}", exact=True).click()
        page.get_by_role("button", name=f"Delete frame {BOUND}", exact=True).click()
        _confirm_delete(page)

        # 409 frame_bound -> the DISTINCTIVE unbind guidance (design §9a). Asserting
        # the specific remedy wording, not a generic substring, so a mapping that
        # collapses the code to a generic error cannot false-green.
        expect(_plan(page).get_by_role("alert")).to_contain_text("unbind it before deleting")
        # The Frame is NOT deleted -- it still renders and still exists server-side.
        expect(page.get_by_role("button", name=f"Frame {BOUND}", exact=True)).to_be_visible()
        assert any(f.id == BOUND for f in registry.inventory().frames)


def test_delete_frame_with_live_run_shows_finish_guidance(page, registry):
    # SHOWING is bound AND a live Run targets it; the route checks the runtime guard
    # first, so DELETE is refused with frame_in_use (not frame_bound).
    _seed_now_showing(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        page.get_by_role("button", name=f"Frame {SHOWING}", exact=True).click()
        page.get_by_role("button", name=f"Delete frame {SHOWING}", exact=True).click()
        # The dialog lists the live Run it captured when it opened.
        expect(page.get_by_role("dialog")).to_contain_text("Live Runs on it")
        _confirm_delete(page)

        # 409 frame_in_use -> the DISTINCTIVE finish/cancel-the-Run guidance.
        expect(_plan(page).get_by_role("alert")).to_contain_text("finish or cancel")
        expect(page.get_by_role("button", name=f"Frame {SHOWING}", exact=True)).to_be_visible()


def test_drop_tray_frame_onto_plan_gives_distinct_geometry(page, registry):
    # The only frame is origin-stacked -> it starts in the Unplaced tray.
    registry.create_frame(frame_create(ORIGIN, x_mm=0, y_mm=0), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        tray = page.get_by_role("group", name="Unplaced frames")
        item = tray.get_by_role("button", name=ORIGIN, exact=True)
        expect(item).to_be_visible()
        # It is not on the plan yet.
        expect(page.get_by_role("button", name=f"Frame {ORIGIN}", exact=True)).to_have_count(0)

        # Tall viewport so BOTH the plan (top) and the tray (below it) are fully
        # on-screen without scrolling -- mouse coords and getBoundingClientRect then
        # share one stable frame.
        page.set_viewport_size({"width": 1400, "height": 2000})
        svg = _plan_svg(page)
        svg.wait_for(state="visible")
        plan_box = svg.bounding_box()
        for _ in range(20):
            time.sleep(0.05)
            nxt = svg.bounding_box()
            if nxt == plan_box:
                break
            plan_box = nxt
        item_box = item.bounding_box()

        # Press on the tray entry and RELEASE over the plan interior: the frame is
        # dropped onto the plan (PATCH), gaining a distinct non-origin position.
        page.mouse.move(item_box["x"] + item_box["width"] / 2,
                        item_box["y"] + item_box["height"] / 2)
        page.mouse.down()
        page.mouse.move(plan_box["x"] + 0.5 * plan_box["width"],
                        plan_box["y"] + 0.4 * plan_box["height"], steps=8)
        page.mouse.up()

        def _placed():
            frame = next(f for f in registry.inventory().frames if f.id == ORIGIN)
            return frame if (frame.x_mm, frame.y_mm) != (0, 0) else None

        _wait_for(_placed)
        # It now renders on the plan by identity and has LEFT the Unplaced tray.
        expect(page.get_by_role("button", name=f"Frame {ORIGIN}", exact=True)).to_be_visible()
        expect(tray.get_by_role("button", name=ORIGIN, exact=True)).to_have_count(0)


# The top bar's word for Central, and the first-run guidance banner. Behavioral: role/text/visible state only.


def test_health_pill_renders_a_health_state(page, registry):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)

        # Central's word in the top bar, and the way to what it says of itself.
        word = page.get_by_role("status", name="Central", exact=True).get_by_role("link", name=re.compile(r"^Central: \S"))
        expect(word).to_be_visible(timeout=12000)
        expect(word).to_have_attribute("href", "#/hardware")


def test_guidance_banner_leaves_by_itself_when_the_first_frame_exists(page, registry):
    # No frames seeded -> first-run empty wall -> the guidance banner shows. It has no
    # dismissal (console DDD §54): it leaves when a Frame exists, at the next snapshot.
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        guidance = page.get_by_role("note", name="Getting started")
        expect(guidance).to_be_visible()
        registry.create_frame(frame_create(PLACED, x_mm=100, y_mm=100), by="console")
        read_again(page)
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_be_visible()
        expect(page.get_by_role("note", name="Getting started")).to_have_count(0)


# Console DDD W1: the Wall's daily face is read-only (G3); Edit layout owns the writes.


def _plan_writes(page):
    """Every Frame write the page sends from now on (method, path)."""
    writes = []
    page.on("request", lambda request: writes.append(
        (request.method, request.url.split("?")[0].split("/v1/operator/", 1)[-1]))
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}
        and "/v1/operator/frames" in request.url else None)
    return writes


def test_a_drag_on_the_daily_wall_sends_no_write_and_edit_layout_sends_one_patch(page, registry):
    # Two unbound Frames (500 x 300 mm outlines) 2 m apart: the plan spans 2000 x 300 mm, so
    # PLACED is drawn at viewBox x 0..240, y 0..144 and the canvas right of it is empty.
    registry.create_frame(frame_create(PLACED, x_mm=100, y_mm=100), by="console")
    registry.create_frame(frame_create("far-frame", x_mm=1600, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        expect(page.get_by_role("button", name=f"Frame {PLACED}", exact=True)).to_be_visible()
        writes = _plan_writes(page)
        box = _plan_box(page)
        # A drag across the tile and one across the empty canvas: nothing moves or opens.
        _drag(page, box, 120 / 960, 72 / 600, 480 / 960, 72 / 600)
        _drag(page, box, 0.60, 0.30, 0.90, 0.50)
        page.wait_for_timeout(500)
        assert writes == []
        expect(page.get_by_role("form", name="New frame")).to_have_count(0)
        assert next(f for f in registry.inventory().frames if f.id == PLACED).x_mm == 100
        # The daily face offers no write control at all.
        for name in ("Add a Frame by its position", f"Delete frame {PLACED}",
                     f"Edit placement for {PLACED}"):
            expect(page.get_by_role("button", name=name, exact=True)).to_have_count(0)

        edit_layout(page)
        assert current_hash(page) == "#/wall/layout"
        # No Frame page in Edit layout.
        expect(page.get_by_role("tablist", name="Frame settings")).to_have_count(0)
        _drag(page, _plan_box(page), 120 / 960, 72 / 600, 480 / 960, 72 / 600)
        _wait_for(lambda: next(f for f in registry.inventory().frames if f.id == PLACED).x_mm != 100)
        page.wait_for_timeout(300)
        assert writes == [("PATCH", f"frames/{PLACED}")]


def test_done_returns_to_the_daily_face(page, registry):
    registry.create_frame(frame_create(PLACED, x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        bar = edit_layout(page)
        page.get_by_role("button", name=f"Frame {PLACED}", exact=True).click()
        expect(page.get_by_role("button", name=f"Delete frame {PLACED}", exact=True)).to_be_visible()
        bar.get_by_role("button", name="Done", exact=True).click()
        expect(page.get_by_role("button", name="Edit layout", exact=True)).to_be_visible()
        assert current_hash(page) == "#/wall"


def test_a_tray_entry_on_the_daily_wall_opens_its_page_and_offers_no_delete(page, registry):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        tray = page.get_by_role("group", name="Unplaced frames")
        expect(tray.get_by_role("button", name=f"Delete frame {ORIGIN}", exact=True)
               ).to_have_count(0)
        tray.get_by_role("button", name=ORIGIN, exact=True).click()
        expect(page.get_by_role("tab", name="Overview", exact=True)).to_have_attribute(
            "aria-selected", "true")
        assert current_hash(page) == f"#/wall/frames/{ORIGIN}/overview"
        page.go_back()
        edit_layout(page)
        expect(page.get_by_role("group", name="Unplaced frames").get_by_role(
            "button", name=f"Delete frame {ORIGIN}", exact=True)).to_be_visible()


def test_to_finish_lists_each_frames_missing_step_with_its_link(page, registry):
    _seed(registry)  # three unbound Frames, one of them not on the plan
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        listing = page.get_by_role("list", name="To finish", exact=True)
        expect(listing.get_by_role("listitem")).to_have_text([
            re.compile(rf"^{name}\W*{left}\s*{where}\W*$") for name, left, where in (
                (ORIGIN, "Not on the plan", "Edit layout"), (ORIGIN, "Needs a Node", "Hardware"),
                (PLACED, "Needs a Node", "Hardware"), (OTHER_SURFACE, "Needs a Node", "Hardware"))])
        listing.get_by_role("link", name=f"Hardware: {PLACED}", exact=True).click()
        expect(page.get_by_role("tab", name="Hardware", exact=True)).to_have_attribute(
            "aria-selected", "true")
        page.go_back()
        listing.get_by_role("link", name=f"Edit layout: {ORIGIN}", exact=True).click()
        expect(page.get_by_role("group", name="Editing layout", exact=True)).to_be_visible()
        # Structural to-dos are not attention: the strip and the page never say "to set up".
        expect(page.get_by_text(re.compile("to set up", re.I))).to_have_count(0)


# Frame box run fb-14: each Frame is drawn at its size on the wall, its Position box's share of
# its Display's own size, never a typed one; a click on empty canvas places a new Frame.
SIZED = "sized-frame"
UNSIZED = "unsized-frame"


def _sized(registry, serial: str, output_id: str, size_mm: tuple[int, int]) -> None:
    """The Pi's Output report stating the display's size, recorded off Playwright's running loop."""
    report = OutputReport(output_id, True, SERIAL_DISPLAY, MODE, (), None, None, None, None, size_mm)
    with ThreadPoolExecutor(1) as pool:
        pool.submit(_recorded, registry, serial, output_id, SERIAL_DISPLAY,
                    data=encode_output_report(report)).result()


def _shape(locator) -> float:
    box = locator.bounding_box()
    return box["width"] / box["height"]


def test_a_bound_frame_is_drawn_at_its_displays_size_and_an_unbound_one_as_a_dashed_outline(page, registry):
    """A Frame bound to a Display stating 950 x 540 mm, its box the whole screen, is drawn 950 x 540
    beside an unbound Frame's 500 x 300 mm outline labelled "size not known yet"."""
    pi = enroll_pi(registry, "pi-a")
    registry.create_frame(frame_create(SIZED, x_mm=100, y_mm=100), by="console")
    registry.create_frame(frame_create(UNSIZED, x_mm=1200, y_mm=100), by="console")
    _bind(registry, SIZED, pi, "HDMI-A-1")
    _sized(registry, "pi-a", "HDMI-A-1", (950, 540))
    assert next(frame for frame in registry.inventory().frames if frame.id == SIZED).size_mm == (950, 540)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        sized = page.get_by_role("button", name=f"Frame {SIZED}", exact=True)
        unsized = page.get_by_role("button", name=f"Frame {UNSIZED}", exact=True)
        expect(page.get_by_role("group", name=f"Frame {UNSIZED} status", exact=True)).to_contain_text("size not known yet")
        expect(page.get_by_role("group", name=f"Frame {SIZED} status", exact=True)).not_to_contain_text("size not known yet")
        sized_rect, unsized_rect = sized.locator("rect"), unsized.locator("rect")
        assert abs(_shape(sized_rect) - 950 / 540) < 0.02
        assert abs(_shape(unsized_rect) - 500 / 300) < 0.02
        assert abs(sized_rect.bounding_box()["width"] / unsized_rect.bounding_box()["width"] - 950 / 500) < 0.02
        assert "plan__rect--unsized" in (unsized_rect.get_attribute("class") or "")
        assert "plan__rect--unsized" not in (sized_rect.get_attribute("class") or "")


def test_a_click_on_the_empty_plan_places_a_new_frames_top_left(page, registry):
    _seed_empty_wall(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        edit_layout(page)
        box = _plan_box(page)
        page.mouse.click(box["x"] + 0.25 * box["width"], box["y"] + 0.5 * box["height"])
        form = page.get_by_role("form", name="New frame")
        form.get_by_label("Frame id", exact=True).fill("clicked")
        form.get_by_role("button", name="Create frame", exact=True).click()
        expect(page.get_by_role("button", name=re.compile(r"^Frame \d+$"))).to_be_visible()
        clicked = next(frame for frame in registry.inventory().frames if frame.id == "clicked")
        assert abs(clicked.x_mm - 0.25 * 960 * SCALE) <= TOL   # ~1000
        assert abs(clicked.y_mm - 0.5 * 600 * SCALE) <= TOL    # ~1250


def test_a_frame_and_a_wall_are_renamed_from_where_they_are_named(page, registry):
    """Rename is in the Frame's More menu and beside the wall (#92, #94): a name another Frame has is refused
    in the dialog, which keeps what was typed; a name taken shows at once, and the focus goes back."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        page.get_by_role("button", name=f"Frame {PLACED}", exact=True).click()
        more = page.get_by_role("button", name=f"More actions for {PLACED}", exact=True)
        more.click()
        page.get_by_role("menuitem", name="Rename", exact=True).click()
        dialog = page.get_by_role("dialog", name=f"Rename {PLACED}", exact=True)
        dialog.get_by_label("Frame name", exact=True).fill(OTHER_SURFACE.upper())
        dialog.get_by_role("button", name="Save name", exact=True).click()
        expect(dialog.get_by_text("That name is taken")).to_be_visible()
        dialog.get_by_label("Frame name", exact=True).fill("Over the sofa")
        dialog.get_by_role("button", name="Save name", exact=True).click()
        expect(dialog).to_have_count(0)
        expect(frame_heading(page, "Over the sofa")).to_be_visible()
        expect(page.get_by_role("button", name="More actions for Over the sofa", exact=True)).to_be_focused()

        page.go_back()
        page.get_by_role("button", name="Rename wall", exact=True).click()
        dialog = page.get_by_role("dialog", name=re.compile("^Rename Wall"))
        dialog.get_by_label("Wall name", exact=True).fill("Living room")
        dialog.get_by_role("button", name="Save wall name", exact=True).click()
        expect(dialog).to_have_count(0)
        expect(page.get_by_role("combobox", name="Wall", exact=True).locator("option:checked")).to_have_text("Living room")
