"""Output interrupted, end to end (console DDD §15, bead C1).

The production app on the loopback harness, with a real Output loss recorded through
Central's own services (tests/support/node_rig.py `rig`): two Frames bound to one Player's two
Outputs inside one Run, and Display Host reporting Output 0 disconnected on its display line. Central serves the loss on the operator
snapshot (current Bindings only), and the Pi page's HDMI port row states it (its evidence under the
row's Details). Since decision 0036
a Frame's tile, the Run's Frame chips and Home say only the status Central composes, whose table
has no row for an Output's interruption: they claim nothing about it (and never Showing for a Frame
whose Pi sent no report). Every assertion is behavioural.
"""

import os
import re

import pytest
from console_tasks import connect, frame_name, go, open_node
from operator_harness import operator_server, tile_health
from playwright.sync_api import expect
from support.console_words import PLAYING
from support.devices import node_of
from support.node_rig import rig
from support.output_report import report_modes
from support.player_state import heard_in
from test_fleet_attempts import DEVICE_ID
from test_registry import frame

from central.registry import FramePlacement
from contracts.liveness import SILENT_AFTER_SECONDS

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

TIME = r"\d\d:\d\d(:\d\d)?( UTC)?"
LOST, KEPT = "node-f0", "node-f1"
NAME = f"{LOST} and {KEPT} Node"   # by the Frames it feeds (central/fleet/node_names.py)


def _seed(registry):
    """rig's two bound Frames, placed on the plan, with Output 0's loss recorded, and the Player
    heard (its session socket: liveness, central/infra/player_contact_store.py)."""
    _, player, _, surfaces = rig(registry)
    with registry.db.transaction() as conn:
        heard_in(conn, player["player_id"], player["authority_epoch"], registry.clock.utc())
    for index, frame_id in enumerate((LOST, KEPT)):
        registry.place_frame(frame_id, FramePlacement(x_mm=100 + 500 * index, y_mm=100), by="console")
    report_modes(registry, DEVICE_ID, (surfaces[0].output.output_id,), None)  # the display line
    return player["player_id"], surfaces[0]


def test_a_served_interruption_shows_on_the_output_row_and_no_tile_claims_the_frame_shows(page, registry):
    _seed(registry)
    registry.clock.advance(SILENT_AFTER_SECONDS + 1)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        # The tile says Central's status: its Player enrolled a while ago and sent no report about the Frame, so
        # nothing is claimed of either Frame, the interrupted one least of all.
        for frame_id in (LOST, KEPT):
            health = tile_health(page, frame_id)
            expect(health).to_have_text("Can't tell")
            expect(health).to_have_accessible_name("Can't tell")
            expect(health).to_have_class(re.compile(r"\bhealth--unknown\b"))

        go(page, "now")
        for frame_id in (LOST, KEPT):
            expect(page.get_by_role("list", name=PLAYING["frames"], exact=True).get_by_role("listitem").filter(
                has_text=frame_id)).to_contain_text("Can't tell")

        # The interruption itself is stated where the Output is: the Node's page, on that port alone.
        open_node(page, NAME)
        for port, told in (("HDMI 1", True), ("HDMI 2", False)):
            section = page.get_by_role("region", name=port, exact=True)
            for details in section.get_by_role("button", name=re.compile(r"^Details( of |$)")).all():
                details.click()
            said = expect(section)
            (said.to_contain_text if told else said.not_to_contain_text)(
                re.compile(rf"The Player last lost this port at {TIME}"))


def test_a_frame_newly_bound_to_the_lost_output_shows_nothing(page, registry):
    player_id, old = _seed(registry)
    registry.unbind(LOST, expected_generation=old.binding_generation, by="console")
    frame(registry, "replacement")
    registry.place_frame("replacement", FramePlacement(x_mm=1100, y_mm=100), by="console")
    registry.bind("replacement", node_of(registry, player_id), old.output.output_id, expected_generation=0, by="console")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        replacement = tile_health(page, "replacement")
        expect(replacement).to_have_text("Check its Position")
        expect(replacement).not_to_have_accessible_name(re.compile("interrupted"))
        # Its Position to check is the Wall's To finish item, not a problem (console DDD G2),
        # and nothing anywhere claims the old interruption for it.
        expect(page.get_by_role("list", name="To finish", exact=True)).to_contain_text(
            re.compile(r"replacement\W*Needs calibration"))
        go(page, "home")
        expect(page.get_by_role("main").get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()
        expect(page.get_by_role("main")).not_to_contain_text("interrupted")
        open_node(page, f"replacement and {KEPT} Node")
        port = page.get_by_role("region", name="HDMI 1", exact=True)
        expect(port).to_contain_text(f"Feeds Frame {frame_name(registry, 'replacement')}")
        for details in port.get_by_role("button", name=re.compile(r"^Details( of |$)")).all():
            details.click()
        expect(port).not_to_contain_text("lost this port")
