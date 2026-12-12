"""The Frame output, read in one place (follow-ups 2026-10-11, slice A1; run ledger
.claude/runs/photo-4.md). Owner, 2026-10-11: compatibility must be "measuring against the Frame
output and not the Display".

`contracts.models.frame_output` turns a Frame's Position (its box) and the size
its Output last reported into its picture's pixels; `central.infra.display_store.frame_outputs_in`
is the one read of every Frame's, which the media worker reaches as `PgPhotoLibrary.frame_outputs`.
Frame box run fb-8: it also reads the Frame's "Shows videos" and its physical size, the box's share
of the seen Display's size.
"""
from __future__ import annotations

from support.devices import node_of
from support.frames import frame_create
from support.position import save_position
from test_display_identity import _bind, _report, enroll_pi
from test_display_size import _sized
from test_registry import enroll, report_modes

from central.db import ProcessTransactionClock
from central.infra.display_store import frame_outputs_in
from central.infra.photo_library_store import PgPhotoLibrary
from central.installation_models import FrameOutput
from contracts.models import Calibration, PositionBox, frame_output

# A centred box half the screen's width and height: a half-size mat opening.
OPENING = Calibration(fit=PositionBox(left=0.25, top=0.25, width=0.5, height=0.5))


def test_no_reported_output_has_no_frame_output():
    for output in (None, (0, 0), (1920, 0)):
        assert frame_output(OPENING, output, 0) is None


def test_the_frame_output_follows_the_position_not_the_display():
    """A half-size mat opening on a 1,920 x 1,080 Output needs 960 x 540, not the Display's size."""
    assert frame_output(OPENING, (1920, 1080), 0) == (960, 540)


def test_every_frame_reads_its_frame_output_by_frame_id(registry):
    """A bound Frame with a reported Output reads its picture's pixels; a Frame whose Output
    reports no mode (disconnected) and an unbound Frame read None for both; ordered by frame id."""
    player, _key, request = enroll(registry, count=2)
    registry.create_frame(frame_create("c-lounge"), by="console")
    registry.create_frame(frame_create("a-hall"), by="console")
    registry.create_frame(frame_create("b-attic"), by="console")
    registry.bind("c-lounge", node_of(registry, player["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
    registry.bind("b-attic", node_of(registry, player["player_id"]), "HDMI-A-2", expected_generation=0, by="console")
    save_position(registry, "c-lounge", OPENING)
    report_modes(registry, request.device_id, ("HDMI-A-2",), None)
    with registry.db.transaction() as conn:
        outputs = frame_outputs_in(conn)
    assert outputs == (
        FrameOutput(frame_id="a-hall", turn=0, video=True, output_px=None, display_px=None,
                    size_mm=None),
        FrameOutput(frame_id="b-attic", turn=0, video=True, output_px=None, display_px=None,
                    size_mm=None),
        FrameOutput(frame_id="c-lounge", turn=0, video=True, output_px=(960, 540),
                    display_px=(1920, 1080), size_mm=None),
    )
    store = PgPhotoLibrary(registry.db, times=ProcessTransactionClock(registry.clock))
    assert store.frame_outputs() == outputs


def test_a_turned_frames_box_reads_its_frame_output_on_the_screen_as_it_hangs(registry):
    """A box across the whole width and 1215 pixels high of a 3840 x 2160 Output hung a quarter
    turn: the screen is 2160 x 3840, so its Frame output is 2160 x 1215 and its turn is the Frame's
    (frames.turn)."""
    player, _key, _request = enroll(registry, count=1, size=(3840, 2160))
    registry.create_frame(frame_create("lounge"), by="console")
    registry.bind("lounge", node_of(registry, player["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
    generation = next(frame for frame in registry.inventory().frames if frame.id == "lounge").generation
    registry.turn_frame("lounge", 90, expected_generation=generation, by="console")
    save_position(registry, "lounge", Calibration(fit=PositionBox(top=1313 / 3840, height=1215 / 3840)))
    with registry.db.transaction() as conn:
        outputs = frame_outputs_in(conn)
    assert outputs == (FrameOutput(frame_id="lounge", turn=90, video=True, output_px=(2160, 1215),
                                   display_px=(3840, 2160), size_mm=None),)


def test_no_frame_reads_nothing(registry):
    with registry.db.transaction() as conn:
        assert frame_outputs_in(conn) == ()


def test_a_frame_reads_its_videos_setting_and_its_size_from_its_display(registry):
    """Frame box run fb-8: "Shows videos" is the Frame's own (frames.video); its physical size is
    its box's share of the seen Display's picture area (950 x 540 mm here: a box half as wide and
    high is 475 x 270 mm); a Display that states no size gives none."""
    pi = enroll_pi(registry, "pi-a")
    _report(registry, "pi-a", "HDMI-A-1", None, current_mode=(1920, 1080))
    registry.create_frame(frame_create("kitchen"), by="console")
    _bind(registry, "kitchen", pi, "HDMI-A-1")
    save_position(registry, "kitchen", OPENING)
    registry.set_frame_video("kitchen", False, by="console")
    with registry.db.transaction() as conn:
        [unsized] = frame_outputs_in(conn)
    assert (unsized.video, unsized.size_mm, unsized.output_px) == (False, None, (960, 540))
    _sized(registry, "pi-a", "HDMI-A-1", (950, 540))
    with registry.db.transaction() as conn:
        [sized] = frame_outputs_in(conn)
    assert sized.size_mm == (475, 270)
