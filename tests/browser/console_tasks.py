"""Task-level browser helpers: what an operator does, named by the section it happens in.

Bead 0 of the console passes C+D (docs/operator-console-ux-pass2-flow.md §9). The tests
state *what* they do (go to Scenes, author a Scene, schedule it, show it now, open a Frame's page at a
tab); these helpers own *how* today's layout does it. When the layout moves (bead 1b: the
sidebar and hash routes; beads 2-5: step flows), the helpers change and the call sites do
not. Labels and accessible names never change when a control moves (§3 rule 3), so the
helpers use the same names the tests always have.

Tests that are *about* a form (its validation, focus, descriptions or chooser contents) keep
their direct locators; these helpers are for tests that only need the task done.

As of bead 1b each section is a page with its own hash route (#/now, #/scenes, #/schedule,
#/sources, #/wall, #/hardware), reached from the sidebar. As of decision 0036 the console lands on
Home (#/home), which holds what is wrong (the attention strip and the Needs attention page are
gone), and below 768 px the sidebar is a drawer opened by the bottom tabs' More. As of Console by Domain (E1 U1) the boxes live on Hardware: a list with one row per
Node in groups, and one page per Node (#/hardware/<device-id>: everything done to one
Node, its name the page's level-1 heading), opened with `open_node`.
Signing in always lands on #/home (decision 0036), so a test that needs another page goes
to it. As of console DDD W1 the Wall's daily face is read-only: drawing, moving and deleting
Frames happen in Edit layout (#/wall/layout), opened with `edit_layout`.

As of bead 2 a Scene is made in the Scene flow (#/scenes/new/<step>): "New Scene" on the
Scenes page, then Kind → Photos → Frames → [Media per frame] → Playback → Review, one step
at a time behind Continue. `author_scene` walks it; `start_scene`, `scene_continue` and
`scene_form` are its parts, for tests about the flow's own steps.

A Source is made in the Photo source editor (#/sources/new/query, roadmap 4): "New Photo
source" opens an unsaved Source whose pool fills as Immich is read; Name and Save Photo source work at any
time. `add_source` makes one; `start_source` and `source_editor` are its parts. A connection
must be seeded first (tests/browser/photo_seed.py).

As of bead 4 a Schedule (Central's Program) is made in the Schedule flow
(#/schedule/new/<step>): the page's new-Schedule button, then Scene → When → Review.
`schedule_program` walks it; `start_schedule`, `schedule_continue` and `schedule_form` are its
parts. The Schedule page's parts and every name they carry are in schedule_page.py, read from
the console's own words (console_words.py), so these helpers type no Schedule copy.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote

import schedule_page
from operator_harness import home_stream_settled, pause_page_clock, sign_in
from playwright.sync_api import expect
from support.console_words import PLAYING, SCENE, scene_words

from central.fleet.node_names import node_names_in

# The sections of §6, grouped as its route tables group them, and their sidebar labels
# (each page's <h1> reads the same).
SHOW_SECTIONS = frozenset({"now", "scenes", "never-show", "schedule", "sources"})
WALL_SECTIONS = frozenset({"wall"})
FLEET_SECTIONS = frozenset({"hardware", "releases"})
SETTINGS_SECTIONS = frozenset({"photo-library", "photo-fit", "house", "lights", "home-assistant", "paper-profiles", "notifications",
                              "people-and-access"})
SECTIONS = SHOW_SECTIONS | WALL_SECTIONS | FLEET_SECTIONS | SETTINGS_SECTIONS | {"home"}
LABELS = {
    "home": "Home",
    "now": "Now", "scenes": "Scenes", "never-show": "Never show list", "schedule": "Schedule", "sources": "Sources",
    "wall": "Wall", "hardware": "Hardware", "releases": "Releases",
    "photo-library": "Photo library", "photo-fit": "Photo fit", "house": "House", "lights": "House › Lights",
    "home-assistant": "Home Assistant", "paper-profiles": "Paper profiles", "notifications": "Notifications",
    "people-and-access": "People and access",
}

# The Frame page's tab keys (routes.js TABS) and their labels.
TABS = {"overview": "Overview", "position": "Position", "lighting": "Lighting", "picture": "Picture",
        "power": "Power", "hardware": "Hardware"}


def go(page, section):
    """Show `section`: one of "home", "now", "scenes", "schedule", "sources", "wall", "hardware",
    "releases" or a Settings page. Name the section the test is about (a Run test goes to "now", a
    Schedule test to "schedule").

    Clicks the section's sidebar link by its accessible name; on a narrow screen, where
    the sidebar is a drawer, opens the drawer with the bottom tabs' "More" first. Waits for the
    page's heading. The Wall link returns to the Wall as it was last shown (a Frame's page and tab).
    """
    if section not in SECTIONS:
        raise ValueError(f"unknown console section {section!r}; expected one of {sorted(SECTIONS)}")
    sidebar = page.get_by_role("navigation", name="Sections", exact=True)
    menu = more_tab(page)
    expect(sidebar.or_(menu)).to_be_visible()  # the shell is shown (signed in)
    if menu.is_visible():
        menu.click()
        sidebar = page.get_by_role("dialog", name="Menu", exact=True).get_by_role(
            "navigation", name="Sections", exact=True)
    sidebar.get_by_role("link", name=nav_name(LABELS[section])).click()
    expect(section_heading(page, section)).to_be_visible()


def nav_name(label):
    """A menu entry's accessible name, with the count it may carry ("Hardware, 1 needs you")."""
    return re.compile(rf"^{re.escape(label)}(,|$)")


def bottom_tabs(page):
    """The phone's navigation (below 768 px): Home, Show now, Schedule and More, which opens the
    drawer "Menu" holding the sidebar's sections."""
    return page.get_by_role("navigation", name="Main", exact=True)


def house_problems(page):
    """Home's cards for a trouble of the whole house (decision 0038, N3 = A); none while there is none."""
    return page.get_by_role("main").get_by_role("group", name="The house's problems", exact=True).get_by_role("group")


def look_rows(page):
    """Home's rows, one per Frame that needs a look: its name, its word, since when and Find the cause."""
    return page.get_by_role("main").get_by_role("list", name="Frames that need a look", exact=True).get_by_role("listitem")


def cause_link(scope, name):
    """Find the cause for the Frame `name` (its name follows for a screen reader alone, so a browser may put a
    space before the colon)."""
    return scope.get_by_role("link", name=re.compile(rf"^Find the cause ?: {re.escape(name)}$"))


def house_word(page):
    """The house word in the top bar, on every page: a link to Home named "House: <word>"."""
    return page.get_by_role("banner").get_by_role("link", name=re.compile(r"^House: "))


def section_heading(page, section):
    """The page's level-1 heading once `section` is shown: its label, except that the Wall's link
    may return to a Frame's page, which names the Frame (wallRoutes.jsx `ownsHeading`), and a Pi's
    page names the Pi (fleetRoutes.jsx `ownsHeading`)."""
    if section == "wall":
        return page.get_by_role("heading", level=1, name=re.compile(
            "^(?!(?:" + "|".join(label for key, label in LABELS.items() if key != "wall") + ")$|Node ).+"))
    if section == "hardware":
        return page.get_by_role("heading", level=1, name=re.compile(r"^(Hardware|.+ Node|Node( .+)?)$"))
    return page.get_by_role("heading", level=1, name=LABELS[section], exact=True)


def edit_layout(page):
    """Open the Wall's Edit layout mode from its daily face (the Wall must be shown): click
    **Edit layout** and wait for its "Editing layout" bar. Returns that bar (its Done)."""
    page.get_by_role("button", name="Edit layout", exact=True).click()
    bar = page.get_by_role("group", name="Editing layout", exact=True)
    expect(bar).to_be_visible()
    return bar


def current_hash(page):
    """The console's route as the location says it now (`#/…`)."""
    return page.evaluate("window.location.hash")


def visit(page, route):
    """Follow hash `route` ("#/…") in the loaded console, as a typed URL or a bookmark
    does: a new history entry, and no page load."""
    page.evaluate("(route) => { window.location.hash = route; }", route)


def visible_page(page):
    """The page on screen, to scope negative checks to what is on screen.

    Show pages stay mounted and `hidden` when not current (§3 rule 2), and
    `get_by_text(...).to_have_count(0)` counts hidden DOM too (`get_by_role` does not), so a
    negative text check is scoped through this: `main`'s one page without `hidden`.
    """
    return page.locator("main > section:not([hidden])")


def frame_name(registry, frame_id):
    """A Frame's name (#94), its page's heading: Central names a new Frame "Frame N" until it is
    renamed."""
    return next(frame.name for frame in registry.inventory().frames if frame.id == frame_id)


def frame_heading(page, name=None):
    """The Frame page's level-1 heading: the Frame's name (`frame_name`), or, with no name, any
    Frame page's (a level-1 heading other than the Wall's)."""
    if name is None:
        return page.get_by_role("heading", level=1, name=re.compile(r"^(?!Wall$).+"))
    return page.get_by_role("heading", level=1, name=name, exact=True)


def node_called(registry, device_id):
    """A Node's one name now, on every page (central/fleet/node_names.py): given, else its Frames', else its
    serial's. It follows a bind, an unbind and a rename: ask again after one."""
    with registry.db.transaction() as conn:
        return node_names_in(conn)[device_id].called


def node_name(registry, player_id):
    """The one name of the Node this Player runs on (`node_called`)."""
    return node_called(registry, next(p.device_id for p in registry.inventory().players if p.id == player_id))


def port_choice(scope, node, port="HDMI 1"):
    """A free HDMI port in the Frame page's chooser (domain/port-choice.ts): "Hall Node · HDMI 1", then its
    Display's name or "no display seen" where Central serves the port."""
    return scope.get_by_role("radio", name=re.compile(rf"^{re.escape(f'{node} · {port}')}( · .+)?$"))


def more_tab(page):
    """The bottom tabs' More, whatever it says needs a person on Hardware ("More, 1 needs you on Hardware")."""
    return bottom_tabs(page).get_by_role("button", name=re.compile(r"^More(,|$)"))


def hardware_list(page):
    """The Hardware list on screen: the region "Nodes", its groups' tables inside."""
    return page.get_by_role("region", name="Nodes", exact=True)


def open_node(page, name):
    """Go to Hardware and follow the list's link to the page of the Node named `name`
    (`node_name`); waits for the page's level-1 heading (the Node's name) and returns the page on
    screen. The one way to a Node's page."""
    go(page, "hardware")
    hardware_list(page).get_by_role("link", name=name, exact=True).click()
    expect(page.get_by_role("heading", level=1, name=name, exact=True)).to_be_visible()
    return visible_page(page)


# The console's pinned axe-core, and the catalog walker's options: axe's page-level rules judge a
# whole document, not a part of one.
AXE = Path(__file__).resolve().parents[2] / "central" / "console" / "node_modules" / "axe-core" / "axe.min.js"
AXE_OPTIONS = {"rules": {rule: {"enabled": False}
                         for rule in ("landmark-one-main", "page-has-heading-one", "region")}}


def axe_violations(page, selector: str = "main") -> list[dict]:
    """Inject the console's pinned axe-core (central/console/node_modules/axe-core/axe.min.js) and
    return its violations under `selector`, with the catalog walker's options."""
    if not page.evaluate("typeof window.axe !== 'undefined'"):
        # Evaluated, not added as a script tag: the console's Content Security Policy refuses an
        # inline script, and Playwright's evaluation is not a page script.
        page.evaluate(AXE.read_text())
    return page.evaluate(
        "([selector, options]) => axe.run(selector, {...options, resultTypes: ['violations']}).then("
        "r => r.violations.map(v => ({id: v.id, impact: v.impact, "
        "nodes: v.nodes.map(n => n.target.join(' '))})))", [selector, AXE_OPTIONS])


def connect(page, origin, section=None, *, paused_at=None):
    """Sign in (operator_harness.sign_in, owned by pass A), then `go` to `section` if given.

    With `paused_at` (Unix seconds), Playwright's clock is installed and paused there first
    (operator_harness.pause_page_clock), so the console's timers run only when the test
    runs the clock. It returns once Home's changes stream has opened and its opening read has landed
    (operator_harness.home_stream_settled), so a poll the test drives never meets that read in flight.
    """
    if paused_at is not None:
        pause_page_clock(page, paused_at)
    with home_stream_settled(page):     # the read Home's changes stream asks as it opens has landed (0039)
        sign_in(page, origin)
    if section is not None:
        go(page, section)


# The Scene flow's kinds (flow design §7 J4, step 1), by their labels.
LIVE = "Live from a Source"
HAND_PICKED = "Hand-picked per frame"


def scene_form(page):
    """The Scene flow's current step: the form "Author a Scene" in the Scenes region. Every
    step renders it, with the step's fields and its Back and Continue (Review: Save Scene or
    Replace Scene)."""
    return page.get_by_role("region", name="Scenes", exact=True).get_by_role(
        "form", name="Author a Scene", exact=True)


def scene_continue(page, step=None):
    """Press the current step's Continue; with `step` (a stepper label such as "Frames"),
    wait until that step shows."""
    scene_form(page).get_by_role("button", name="Continue", exact=True).click()
    if step is not None:
        expect(page.get_by_role("navigation", name="Steps", exact=True).locator(
            "[aria-current=step]")).to_contain_text(step)


def start_scene(page, *, hand_picked=False):
    """Go to Scenes, press "New Scene", answer Kind (live, or hand-picked per frame) and
    Continue; returns the flow's form, now on the Frames step (Frames come before Photos since
    follow-ups C1)."""
    go(page, "scenes")
    page.get_by_role("region", name="Scenes", exact=True).get_by_role(
        "button", name="New Scene", exact=True).click()
    form = scene_form(page)
    form.get_by_label(HAND_PICKED if hand_picked else LIVE, exact=True).check()
    scene_continue(page, "Frames")
    return form


def scene_frames_then_photos(page, form, frames, source=None):
    """From the Frames step: choose `frames`, Continue to Photos and, with `source`, choose it."""
    for frame_id in frames:
        form.get_by_label(f"Target frame {frame_id}", exact=True).check()
    scene_continue(page, "Photos")
    if source is not None:
        choose_source(form, source)


def author_scene(page, scene_id, source, frames, *, seconds=None, loop=None, submit=True):
    """Author a Scene from Source `source` on `frames` through the Scene flow and,
    with `submit`, save it.

    `frames` is the target frame ids for a Scene live from the source, or a
    {frame_id: asset_id} mapping for one hand-picked per frame with that item chosen on
    each frame. The flow runs Kind → Frames → Photos → [Media per frame] → Playback →
    Review. `seconds` fills "Each photo shows for" and `loop` sets "Keep repeating" (under
    Playback's Advanced); None keeps each default. `scene_id` is typed
    as the Scene name on Review, so it must be an id the name rule keeps as is (lowercase
    words joined by hyphens), unless the test is about the name rule.

    With `submit`, saves, waits for the saved Scene's card and returns the save's PUT
    response. Without it, returns the flow's form on Review, filled and unsaved.
    """
    picks = frames if isinstance(frames, Mapping) else None
    form = start_scene(page, hand_picked=picks is not None)
    scene_frames_then_photos(page, form, frames, source)
    if picks is not None:
        scene_continue(page, "Media per frame")
        for frame_id, asset_id in picks.items():
            form.get_by_label(f"Media for frame {frame_id}", exact=True).select_option(asset_id)
    scene_continue(page, "Playback")
    if seconds is not None:
        form.get_by_label("Each photo shows for", exact=True).fill(str(seconds))
    if loop is not None:
        form.get_by_role("button", name="Advanced", exact=True).click()
        form.get_by_label("Keep repeating", exact=True).set_checked(loop)
    scene_continue(page, "Review")
    form.get_by_label("Scene name", exact=True).fill(scene_id)
    if not submit:
        return form
    route = f"/v1/operator/scenes/{scene_id}" + ("/authored" if picks is not None else "")
    with page.expect_response(
        lambda r: r.url.endswith(route) and r.request.method == "PUT"
    ) as info:
        form.get_by_role("button", name="Save Scene", exact=True).click()
    # Listed before anything can use it (proves the refresh after the save landed).
    expect(page.get_by_role("region", name="Scenes", exact=True).get_by_label(
        f"Scene {scene_id}", exact=True)).to_be_visible()
    return info.value


def source_choice(form, source_ref):
    """The Scene flow's Photos step: the card control (a checkbox, or a radio for a hand-picked
    Scene) that chooses the saved Source `source_ref`; its value is the stored ref."""
    return form.get_by_role("group", name="Photo sources", exact=True).locator(
        f'input[value="{source_ref}"]')


def choose_source(form, source_ref):
    """Choose the saved Source `source_ref` on the Scene flow's Photos step (its card's control)."""
    source_choice(form, source_ref).check()


def source_editor(page):
    """The Photo source editor (`#/sources/new/query`, `#/sources/<name>/edit/query`): the
    Sources region while it shows the editor, its Name field first."""
    region = page.get_by_role("region", name="Sources", exact=True)
    expect(region.get_by_label("Name", exact=True)).to_be_visible()
    return region


def start_source(page):
    """Go to Sources and press "New Photo source"; returns the editor once its unsaved Source exists
    (the draft POST answered). A connection must be seeded (tests/browser/photo_seed.py)."""
    go(page, "sources")
    with page.expect_response(lambda r: r.url.endswith("/v1/operator/photo-drafts")
                              and r.request.method == "POST") as created:
        page.get_by_role("region", name="Sources", exact=True).get_by_role(
            "button", name="New Photo source", exact=True).click()
    assert created.value.status == 201, created.value.text()
    return source_editor(page)


def add_source(page, name, *, submit=True):
    """Make a Photo source named `name` (every photo of the one seeded connection): New Photo
    source, the name, Save Photo source. With `submit`, returns the save response once the Source's card is
    listed; without it, returns the editor, named and unsaved."""
    editor = start_source(page)
    editor.get_by_label("Name", exact=True).fill(name)
    if not submit:
        return editor
    with page.expect_response(lambda r: r.url.endswith("/save") and r.request.method == "POST") as info:
        editor.get_by_role("button", name="Save Photo source", exact=True).click()
    if info.value.ok:
        expect(page.get_by_role("region", name="Sources", exact=True).get_by_role(
            "article", name=name, exact=True)).to_be_visible()
    return info.value


def schedule_form(page):
    """The Schedule flow's current step for a new Schedule (schedule_page.create_form). Every
    step renders it, with the step's fields and its Back and Continue (Review: the save)."""
    return schedule_page.create_form(page)


def schedule_continue(page, step=None):
    """Press the Schedule flow's Continue; with `step` (a stepper label: "When" or
    "Review"), wait until that step shows."""
    schedule_form(page).get_by_role("button", name="Continue", exact=True).click()
    if step is not None:
        expect(page.get_by_role("navigation", name="Steps", exact=True).locator(
            "[aria-current=step]")).to_contain_text(step)


def start_schedule(page):
    """Go to Schedule and press its new-Schedule button; returns the flow's form, on the Scene
    step (prefilled with the Scene last saved or picked on a Scene card, if any)."""
    go(page, "schedule")
    schedule_page.new_button(page).click()
    return schedule_form(page)


DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def schedule_program(page, name, scene_id, start, end, priority=None, *, days=None, submit=True):
    """Make Schedule `name` of Scene `scene_id`: every week on `days` (day names; None keeps
    every day), from `start` to `end` ("HH:MM" on the house clock), at `priority` (its words:
    "Normal", "Special event", "Always wins"; None keeps Normal).

    Walks the Schedule flow (flow design §7 J6): Scene → When → Review. `scene_id` None keeps
    the Scene step's prefill. The name is typed on Review; the priority is chosen under
    Review's Advanced.

    With `submit`, saves it (one POST /v1/operator/programs), waits (on success) for that
    Schedule's card and returns the POST response; without it, returns the flow's form on
    Review, filled and unsent.
    """
    form = start_schedule(page)
    if scene_id is not None:
        choose_scene(form, scene_id)
    schedule_continue(page, "When")
    if days is not None:
        for day in DAY_NAMES:
            form.get_by_label(day, exact=True).set_checked(day in days)
    form.get_by_label("Starts", exact=True).fill(start)
    form.get_by_label("Ends", exact=True).fill(end)
    schedule_continue(page, "Review")
    schedule_page.name_field(form).fill(name)
    if priority is not None:
        form.get_by_role("button", name="Advanced", exact=True).click()
        form.get_by_label("Priority", exact=True).select_option(label=priority)
    if not submit:
        return form
    with page.expect_response(
        lambda r: r.url.endswith("/v1/operator/programs") and r.request.method == "POST"
    ) as info:
        schedule_page.save_button(form).click()
    if info.value.ok:
        # Listed before anything can use it (the refresh after the save landed).
        expect(schedule_page.card(page, name)).to_be_visible()
    return info.value


# Review's button with How long on its default, "For 1 hour" (setting #84; decision 0036, slice 3).
SHOW_BUTTON = "Show for 1 hour"


def show_form(page):
    """The Show-now flow's current step: the form "Show a Scene now" in the Runs region.
    Both steps render it (Scene, then Review, whose forward action names How long:
    "Show for 1 hour")."""
    return page.get_by_role("region", name=PLAYING["region"], exact=True).get_by_role(
        "form", name="Show a Scene now", exact=True)


def start_show_now(page, scene_id=None):
    """Go to Now, press "Show now" and, with `scene_id`, choose it as "Scene to
    activate"; returns the flow's form, on its Scene step."""
    go(page, "now")
    page.get_by_role("region", name=PLAYING["region"], exact=True).get_by_role(
        "button", name=SCENE["showNow"], exact=True).click()
    form = show_form(page)
    if scene_id is not None:
        choose_scene(form, scene_id)
    return form


def show_advanced(form):
    """Open Review's Advanced ("Priority", "If it is already running") unless
    it is open already (a priority below its default holds it open)."""
    toggle = form.get_by_role("button", name="Advanced", exact=True)
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")


def show_now(page, scene_id, priority=None, repeat="Leave it running", *, submit=True):
    """Show Scene `scene_id` now and return the activation's POST response.

    Bead 5: the Show-now flow (#/now/show/<step>): "Show now" on Now, Scene →
    Review, then "Show for 1 hour" (every Frame of the Scene, How long on its default).
    `priority` fills "Priority" under Review's
    Advanced; None keeps its default (the highest priority among the live Runs covering
    the Scene's frames, or 0). `repeat` is the label of the "if it is already running"
    choice; its default ("Leave it running") is left as it is. Central answers
    synchronously with an Admission ({status, reason}); the console mints the activation
    id, so the operator never types one. With `submit`, returns once the console says the
    outcome; without it, returns the form on Review.
    """
    form = start_show_now(page, scene_id)
    form.get_by_role("button", name="Continue", exact=True).click()
    expect(form.get_by_role("button", name=SHOW_BUTTON, exact=True)).to_be_visible()
    if priority is not None or repeat != "Leave it running":
        show_advanced(form)
    if priority is not None:
        form.get_by_label("Priority", exact=True).fill(str(priority))
    if repeat != "Leave it running":
        form.get_by_label(repeat, exact=True).check()
    if not submit:
        return form
    with page.expect_response(
        lambda r: r.url.endswith("/v1/operator/activations") and r.request.method == "POST"
    ) as info:
        form.get_by_role("button", name=SHOW_BUTTON, exact=True).click()
    # The outcome is said only after the console's refresh read has landed (useMutate),
    # so whatever the test does next sees the state after the activation.
    expect(page.get_by_role("region", name=PLAYING["region"], exact=True).get_by_label(
        "Show now outcome", exact=True)).to_be_visible()
    return info.value


def open_frame(page, frame_id, tab):
    """Open frame `frame_id`'s page at `tab` ("overview", "position", "picture", "power" or
    "hardware", the Frame page's keys); returns the page on screen.

    Follows the frame's route, `#/wall/frames/<id>/<tab>`, as a typed URL would, and waits for
    the route, a Frame's heading (its name, `frame_heading`) and the tab.
    """
    if tab not in TABS:
        raise ValueError(f"unknown Frame page tab {tab!r}; expected one of {sorted(TABS)}")
    expect(page.get_by_role("banner")).to_be_visible()  # the shell is shown (signed in)
    route = f"#/wall/frames/{quote(frame_id, safe='')}/{tab}"
    visit(page, route)
    expect(page).to_have_url(re.compile(re.escape(route) + "$"))
    expect(frame_heading(page)).to_be_visible()
    expect(page.get_by_role("tablist", name="Frame settings", exact=True).get_by_role(
        "tab", name=TABS[tab], exact=True)).to_have_attribute("aria-selected", "true")
    return visible_page(page)


def source_card_action(page, card, name, action):
    """On the Sources list, a Source card's overflow action: More, then `action` ("Check now",
    "Delete"). The menu opens over the page, outside the card."""
    card.get_by_role("button", name=f"More actions for {name}", exact=True).click()
    page.get_by_role("menuitem", name=action, exact=True).click()


def scene_action(page, scene_id, action):
    """On the Scenes list, a Scene card's overflow action: More, then `action` (SCENE["scheduleIt"],
    SCENE["delete"])."""
    page.get_by_role("button", name=scene_words("menu", id=scene_id), exact=True).click()
    page.get_by_role("menuitem", name=action, exact=True).click()


def scene_choice(form, scene_id):
    """A Scene's radio in Show now's and the Schedule's Scene step."""
    return form.get_by_role("radio", name=f"Choose Scene {scene_id}", exact=True)


def choose_scene(form, scene_id):
    """Choose a Scene in that step, by its card."""
    scene_choice(form, scene_id).check()


def playing_card(page, scene_id):
    """A Scene's card among what plays now (the Now page)."""
    return page.get_by_role("list", name=PLAYING["region"], exact=True).get_by_role(
        "article", name=f"Scene {scene_id}", exact=True)


def playing_details(page, scene_id):
    """That card with its Details open: its state, priority, what it protects and the Scenes it started."""
    card = playing_card(page, scene_id)
    card.get_by_role("button", name="Details", exact=True).click()
    return card


def stop_button(scope):
    """**Stop now** on a playing Scene's card (or the only one in `scope`)."""
    return scope.get_by_role("button", name=re.compile(f"^{PLAYING['stop']}: "))


def finish_button(scope):
    """**Finish** on a playing Scene's card (or the only one in `scope`)."""
    return scope.get_by_role("button", name=re.compile(f"^{PLAYING['finish']}: "))


def read_at_once(reads, done, *, every):
    """Was something read again because of what was answered at `done`, and not by the poll `every` so many
    seconds? The poll's reads are that far apart, so a read that follows the one before it sooner is not the
    poll's, however slow the machine is; one that falls just where the poll's would is told by how soon it came."""
    since = [at for at in reads if at < done][-1:] + [at for at in reads if at >= done]
    return any(done <= at <= done + .25 for at in since) or any(
        later - sooner < every * .9 for sooner, later in zip(since, since[1:], strict=False))
