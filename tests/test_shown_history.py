"""Shown history over PostgreSQL (roadmap 5a, run ledger .claude/runs/photo-5a.md, slice O1):
`PgShownHistory` through the `ShownHistory` port, then coordination's hooks through `Coordinator`
with the Planner's projection scripted (its selections carry a Scene and a pass, as slice W1's
will)."""

import itertools
import random
from types import SimpleNamespace

import pytest
from support.frames import frame_create
from support.house_time import UTC_HOUSE, at, set_house
from test_coordination import publish_fixture_catalog, schedule, setup_players

import central.coordination as coordination
from central.coordination import Coordinator
from central.infra.shown_history_store import PgShownHistory
from central.runtime import Runtime
from central.wall_plan.order import KeptStill, PhotoShowing, last_shown_at, scene_passes
from central.wall_plan.ports import ShownHistory
from contracts.models import Observation

DAY = 86400.0
NOW = 1_000_000_000.0
WEEK = 7 * DAY


def showing(assignment: str, asset: str, *, start: float, end: float | None = None,
            scene: str = "scene", pass_number: int = 1, frame: str = "frame-1",
            fade_in: float = 0, after_end: str = "leave_as_is") -> PhotoShowing:
    return PhotoShowing(assignment_id=assignment, asset_id=asset, frame_id=frame, scene_id=scene,
                        pass_number=pass_number, start=start,
                        end=start + 30 if end is None else end, fade_in=fade_in,
                        after_end=after_end)


@pytest.fixture
def store(registry) -> ShownHistory:
    for frame_id in ("frame-1", "frame-2"):
        registry.create_frame(frame_create(frame_id), by="console")
    return PgShownHistory()


def shown_now(store, conn, *showings: PhotoShowing) -> None:
    """Offer each showing, then report it presented."""
    store.record_selected_in(conn, showings, by="scheduler")
    for item in showings:
        assert store.record_presented_in(conn, item.assignment_id, item.start, by="node")


def test_recording_a_selection_twice_keeps_the_first_row(registry, store):
    first = showing("a-1", "photo-1", start=NOW + 10)
    with registry.db.transaction() as conn:
        store.record_selected_in(conn, [first], by="scheduler")
        store.record_selected_in(conn, [first.model_copy(update={"asset_id": "photo-2"})],
                                 by="scheduler")
        store.record_selected_in(conn, [], by="scheduler")
        history = store.wall_history_in(conn, ["scene"], now=NOW, window_seconds=WEEK, whole_seconds=DAY)
    assert history.selected == (first,)
    assert history.shown == ()


def test_presented_copies_the_selection_once_and_refuses_an_unknown_layer(registry, store):
    offered = showing("a-1", "photo-1", start=NOW - 30, after_end="keep_this_photo", fade_in=2)
    with registry.db.transaction() as conn:
        store.record_selected_in(conn, [offered], by="scheduler")
        assert store.record_presented_in(conn, "a-1", NOW - 29, by="node")
        assert store.record_presented_in(conn, "a-1", NOW - 20, by="node")
        assert not store.record_presented_in(conn, "never-offered", NOW, by="node")
        rows = conn.execute("SELECT assignment_id, presented_at FROM shown_photos").fetchall()
        history = store.wall_history_in(conn, ["scene"], now=NOW, window_seconds=WEEK, whole_seconds=DAY)
    assert [(row["assignment_id"], row["presented_at"]) for row in rows] == [("a-1", NOW - 29)]
    assert history.shown == (offered,)


def test_a_layer_planned_into_night_off_is_not_shown_and_one_outside_it_is(registry, store):
    """Power and the week (F3): planning carries on through Night off, but a photo planned wholly
    into wanted-off time was shown to a dark room. Night off is 23:00 to 07:00 on frame-1 only.
    Mutation probe (P-filter-gone): remove the filter -> the in-Night-off layer is recorded."""
    set_house(registry.db, UTC_HOUSE)
    with registry.db.transaction() as conn:
        conn.execute("""UPDATE singletons SET document = jsonb_set(document, '{night_off,frames}',
                        '{"kind": "frames", "frame_ids": ["frame-1"]}') WHERE name = 'power_policy'""")
    night = at(UTC_HOUSE, "2001-09-09T23:30")
    dark = showing("dark", "photo-1", start=night)
    day = showing("day", "photo-2", start=at(UTC_HOUSE, "2001-09-09T15:00"))
    elsewhere = showing("elsewhere", "photo-3", start=night, frame="frame-2")
    straddling = showing("dawn", "photo-4", start=at(UTC_HOUSE, "2001-09-10T06:59:50"))
    with registry.db.transaction() as conn:
        store.record_selected_in(conn, [dark, day, elsewhere, straddling], by="scheduler")
        assert not store.record_presented_in(conn, "dark", night, by="node")
        for layer in (day, elsewhere, straddling):
            assert store.record_presented_in(conn, layer.assignment_id, layer.start, by="node")
        shown = conn.execute("SELECT assignment_id FROM shown_photos ORDER BY assignment_id").fetchall()
    assert [row["assignment_id"] for row in shown] == ["dawn", "day", "elsewhere"]


def test_wall_history_holds_the_window_the_current_pass_live_selections_and_kept_stills(
        registry, store):
    old_pass = showing("old-pass", "p-old", start=NOW - 20 * DAY, pass_number=1)
    current_old = showing("current-old", "p-cur-old", start=NOW - 10 * DAY, pass_number=2)
    in_window = showing("in-window", "p-window", start=NOW - DAY, pass_number=2)
    other_scene_old = showing("other-old", "q-old", scene="other", start=NOW - 10 * DAY)
    unnamed_in_window = showing("unnamed-window", "u-window", scene="unnamed", start=NOW - DAY)
    # Frame 1 kept a photo, then a later layer kept nothing: nothing is kept there.
    kept_then_cleared = (
        showing("f1-keep", "f1-photo", frame="frame-1", start=NOW - 3 * DAY,
                after_end="keep_this_photo"),
        showing("f1-clear", "f1-next", frame="frame-1", start=NOW - 2 * DAY,
                after_end="keep_nothing"),
    )
    # Frame 2 keeps its photo; a later "leave_as_is" layer changes nothing.
    kept = (
        showing("f2-keep", "f2-photo", frame="frame-2", start=NOW - 2 * DAY, fade_in=2,
                after_end="keep_this_photo"),
        showing("f2-leave", "f2-next", frame="frame-2", start=NOW - DAY),
    )
    live = showing("live", "p-live", start=NOW - 10, end=NOW + 20, pass_number=3)
    ended = showing("ended", "p-ended", start=NOW - 40, end=NOW - 10, pass_number=2)
    with registry.db.transaction() as conn:
        shown_now(store, conn, old_pass, current_old, in_window, other_scene_old,
                  unnamed_in_window, *kept_then_cleared, *kept)
        store.record_selected_in(conn, [live, ended], by="scheduler")
        history = store.wall_history_in(conn, ["scene", "other"], now=NOW, window_seconds=WEEK, whole_seconds=DAY)
    assert {row.assignment_id for row in history.shown} == {
        "current-old", "in-window", "other-old", "unnamed-window", "f1-keep", "f1-clear",
        "f2-keep", "f2-leave"}
    assert history.selected == (live,)
    assert history.kept == (KeptStill(frame_id="frame-2", asset_id="f2-photo",
                                      since=NOW - 2 * DAY + 2),)


def test_thinned_older_rows_answer_every_reader_as_the_whole_history_does(registry, store):
    """Five photos shown over and over for two weeks: the older rows that no reader can tell apart
    stay in the database. What the readers take (each Scene's pass, each photo's last showing, each
    Frame's last picture in a Scene) is the same as from every row, whatever the order."""
    pick = random.Random(7)  # noqa: S311 - a repeatable mix
    rows = []
    for number in range(600):
        scene = pick.choice(("scene", "other"))
        start = NOW - 60 - number * 2000 - pick.random() * 900
        rows.append(showing(f"{pick.choice(('paced', 'assignment'))}-{number}", f"photo-{pick.randrange(5)}", start=start, scene=scene,
                            end=start + pick.choice((30, 60, 1500)),
                            frame=pick.choice(("frame-1", "frame-2")), pass_number=1 + (599 - number) // 40))
    # One photo, one Frame in one Scene and one Scene's pass were last seen days ago.
    rows.append(showing("long-ago", "rare", start=NOW - 5 * DAY, scene="other", pass_number=2))
    rows.append(showing("old-pass", "older", start=NOW - 12 * DAY, scene="resting", pass_number=4))
    rows.append(showing("old-pass-again", "older", start=NOW - 11 * DAY, scene="resting", pass_number=4))
    rows.append(showing("frame-left", "photo-1", start=NOW - 3 * DAY, scene="resting-2", frame="frame-2"))
    rows.append(showing("frame-left-2", "photo-1", start=NOW - 4 * DAY, scene="resting-2"))
    scenes = ["scene", "other", "resting"]
    with registry.db.transaction() as conn:
        shown_now(store, conn, *rows)
        every = store.wall_history_in(conn, scenes, now=NOW, window_seconds=WEEK, whole_seconds=WEEK)
        thinned = store.wall_history_in(conn, scenes, now=NOW, window_seconds=WEEK, whole_seconds=DAY)

    def last_pictures(history):
        latest = {}
        for row in history.shown:
            if row.end >= NOW - WEEK:
                key = (row.frame_id, row.scene_id, row.assignment_id.partition("-")[0])
                start, end = latest.get(key, (row.start, row.end))
                latest[key] = (max(start, row.start), max(end, row.end))
        return latest

    def in_window(history):
        return {asset: end for asset, end in last_shown_at(history).items() if end >= NOW - WEEK}

    def passes(history):
        return {scene: each for scene, each in scene_passes(history).items() if scene in scenes}

    assert passes(thinned) == passes(every)
    assert in_window(thinned) == in_window(every)
    assert last_pictures(thinned) == last_pictures(every)
    recent = {row.assignment_id for row in rows if row.end >= NOW - DAY}
    kept = {row.assignment_id for row in thinned.shown}
    assert recent <= kept
    assert len(kept - recent) < 25 < len(every.shown) - len(recent)


def test_an_older_row_is_read_when_it_is_the_latest_for_any_one_reader(registry, store):
    """Each row here is the latest of one thing only, and `hidden` of nothing. Mutation probe: drop
    any one of the statement's conditions -> the row it finds is missing."""
    def older(name, days, *, asset="busy", scene="other", end=None, pass_number=1):
        return showing(name, asset, start=NOW - days * DAY, scene=scene, pass_number=pass_number,
                       end=None if end is None else NOW - end * DAY)

    needed = {
        "its photo's last": older("assignment-photo", 6, asset="rare"),
        "its photo's last in the current pass": older("assignment-pass", 6, scene="scene", pass_number=2),
        "its Frame's last to end": older("assignment-end", 5, end=2),
        "its Frame's last to start": older("assignment-start", 4),
        "its Frame's last paced one": older("paced-kind", 5.5),
    }
    hidden = (older("assignment-hidden", 5.2), older("assignment-hidden-2", 5.8, scene="scene"),
              older("paced-hidden", 5.9))
    # Later rows elsewhere, so that no photo's or Scene's last is one of the above by chance.
    later = (showing("assignment-busy", "busy", start=NOW - 60, scene="elsewhere"),
             showing("assignment-scene", "other", start=NOW - 50, scene="scene", pass_number=2))
    with registry.db.transaction() as conn:
        shown_now(store, conn, *needed.values(), *hidden, *later)
        history = store.wall_history_in(conn, ["scene"], now=NOW, window_seconds=WEEK, whole_seconds=DAY)
    assert set(history.shown) == {*needed.values(), *later}


def test_the_whole_span_is_read_whole_when_the_no_repeat_window_is_shorter(registry, store):
    """Don't repeat within 0 days makes the window an hour, but a turn of three hours still has to
    know its first picture, though the photo was shown again later in it."""
    first = showing("first", "photo-1", start=NOW - 3 * 3600)
    again = showing("again", "photo-1", start=NOW - 1800, pass_number=2)
    with registry.db.transaction() as conn:
        shown_now(store, conn, first, again)
        history = store.wall_history_in(conn, ["scene"], now=NOW, window_seconds=3600, whole_seconds=DAY)
    assert history.shown == (first, again)


def test_a_named_layer_is_read_however_many_newer_ones_there_are(registry, store):
    """A pause's picture is looked up by its layer, however long the pause: not within the last day,
    nor the latest of anything."""
    paused = showing("assignment-paused", "photo-1", start=NOW - 30 * DAY)
    newer = showing("assignment-newer", "photo-1", start=NOW - 2 * DAY)
    with registry.db.transaction() as conn:
        shown_now(store, conn, paused, newer)
        for named, expected in (((), []), (("assignment-paused", "assignment-newer"), ["assignment-paused"])):
            history = store.wall_history_in(conn, [], now=NOW, window_seconds=WEEK, whole_seconds=DAY,
                                            named=named)
            assert [row.assignment_id for row in history.shown] == [*expected, "assignment-newer"]


def test_a_covered_layer_that_keeps_its_photo_is_kept_though_never_reported_presented(
        registry, store):
    """A covered layer is drawn, so its "keep this photo" applies, but its Player reports only
    visible layers presented (and a report can be lost): the Frame's kept still comes from what
    was offered as well. A layer not yet started keeps nothing yet. Mutation probe: read kept
    stills from presented reports only."""
    presented = showing("f1-shown", "older", frame="frame-1", start=NOW - 300,
                        after_end="keep_this_photo")
    covered = showing("f1-covered", "covered", frame="frame-1", start=NOW - 60, fade_in=1,
                      after_end="keep_this_photo")
    upcoming = showing("f1-next", "upcoming", frame="frame-1", start=NOW + 10,
                       after_end="keep_this_photo")
    with registry.db.transaction() as conn:
        shown_now(store, conn, presented)
        store.record_selected_in(conn, [covered, upcoming], by="scheduler")
        history = store.wall_history_in(conn, ["scene"], now=NOW, window_seconds=WEEK, whole_seconds=DAY)
    assert history.kept == (KeptStill(frame_id="frame-1", asset_id="covered", since=NOW - 59),)


def test_prune_keeps_a_row_399_days_old_and_removes_one_401_days_old(registry, store):
    young = showing("young", "p-young", start=NOW - 399 * DAY - 30)
    old = showing("old", "p-old", start=NOW - 401 * DAY - 30)
    with registry.db.transaction() as conn:
        shown_now(store, conn, young, old)
        store.prune_in(conn, now=NOW)
        shown = conn.execute("SELECT assignment_id FROM shown_photos").fetchall()
        selected = conn.execute("SELECT assignment_id FROM photo_selections").fetchall()
    assert [row["assignment_id"] for row in shown] == ["young"]
    # A selection is kept a day after its layer ends (its presented report may come late).
    assert selected == []


def test_prune_keeps_a_selection_until_a_day_after_its_layer_ends(registry, store):
    recent = showing("recent", "p", start=NOW - DAY + 60, end=NOW - DAY + 90)
    stale = showing("stale", "q", start=NOW - DAY - 90, end=NOW - DAY - 60)
    with registry.db.transaction() as conn:
        store.record_selected_in(conn, [recent, stale], by="scheduler")
        store.prune_in(conn, now=NOW)
        rows = conn.execute("SELECT assignment_id FROM photo_selections").fetchall()
    assert [row["assignment_id"] for row in rows] == ["recent"]


# Through Coordinator: the projection is scripted so its selections carry a Scene and a pass.

@pytest.fixture
def scripted_scene_pass(monkeypatch):
    real = coordination.project

    def project(*args, **kwargs):
        projection = real(*args, **kwargs)
        return projection.model_copy(update={"selections": tuple(
            selection.model_copy(update={"scene_id": "scheduled", "pass_number": 1})
            if selection.asset_id else selection
            for selection in projection.selections)})

    monkeypatch.setattr(coordination, "project", project)


_REPORTS = itertools.count(1)


def observe(coordinator, player, plan, layer, status, *, sequence=None):
    """A Player's report; each its own number unless `sequence` names one sent before."""
    report = Observation(
        plan_id=plan.plan_id, revision=plan.revision, assignment_id=layer.assignment_id,
        authority_epoch=plan.authority_epoch, sequence=sequence or next(_REPORTS),
        observed_at=coordinator.clock.utc(),
        status=status, detail="decode" if status == "failed" else "none")
    coordinator.observe(player["player_id"], report)
    return report


def rows(registry, table):
    with registry.db.transaction() as conn:
        return conn.execute(f"SELECT * FROM {table} ORDER BY starts_at, assignment_id").fetchall()


def test_offers_record_selections_and_only_presented_reports_record_shown(
        registry, scripted_scene_pass):
    player = setup_players(registry, count=1)[0]
    publish_fixture_catalog(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000, media=True)
    plan = coordinator.delivery(player["player_id"], 1)["plan"]
    media = [layer for layer in plan.layers if layer.presentation == "media"]
    assert media
    selected = rows(registry, "photo_selections")
    assert [(row["assignment_id"], row["frame_id"], row["scene_id"], row["pass_number"],
             row["starts_at"], row["ends_at"]) for row in selected] == [
        (layer.assignment_id, "frame-0", "scheduled", 1, layer.start, layer.end)
        for layer in media]

    first, second = media[0], media[1]
    observe(coordinator, player, plan, first, "presented")
    observe(coordinator, player, plan, first, "presented")
    observe(coordinator, player, plan, second, "failed")
    shown = rows(registry, "shown_photos")
    assert [(row["assignment_id"], row["presented_at"]) for row in shown] == [
        (first.assignment_id, registry.clock.utc())]

    # A re-offer of the locked layers records nothing new, even when the photo it would pick
    # changes (a selection's first write wins).
    registry.clock.advance(31)
    publish_fixture_catalog(registry, digest="b" * 64, asset="original-b")
    coordinator.advance()
    again = {row["assignment_id"]: row for row in rows(registry, "photo_selections")}
    for row in selected:
        assert again[row["assignment_id"]] == row


def test_an_observation_sent_again_adds_no_row(registry, scripted_scene_pass):
    """2026-11-16: Central committed a Player's report, then answered lock_busy, and the report
    sent again was a second row. A report is taken once per (Player, epoch, number) however often
    it is sent, and answered alike: at or below its Player's show state mark it writes nothing;
    the next change of state, a new number, moves the mark. Mutation probe: drop the mark's check
    in `Coordinator._observe` -> the show state is rewritten by each repeat."""
    player = setup_players(registry, count=1)[0]
    publish_fixture_catalog(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000, media=True)
    plan = coordinator.delivery(player["player_id"], 1)["plan"]
    layer = next(layer for layer in plan.layers if layer.presentation == "media")

    def mark():
        with registry.db.transaction() as conn:
            return dict(conn.execute(
                "SELECT xmin::text AS version, observed_sequence FROM player_show_state "
                "WHERE player_id=%s", (player["player_id"],)).fetchone())

    sent = observe(coordinator, player, plan, layer, "presented")
    taken = mark()
    assert taken["observed_sequence"] == sent.sequence
    for _ in range(3):
        registry.clock.advance(.5)
        coordinator.observe(player["player_id"], sent)       # the same report, sent again
    assert mark() == taken
    assert [(row["assignment_id"], row["by"]) for row in rows(registry, "shown_photos")] == [
        (layer.assignment_id, "node")]
    failed = observe(coordinator, player, plan, layer, "failed")
    assert mark()["observed_sequence"] == failed.sequence > sent.sequence


def test_the_next_advance_reads_the_shown_history_of_the_plannable_scenes(
        registry, scripted_scene_pass, monkeypatch):
    player = setup_players(registry, count=1)[0]
    publish_fixture_catalog(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000, media=True)
    plan = coordinator.delivery(player["player_id"], 1)["plan"]
    layer = next(layer for layer in plan.layers if layer.presentation == "media")
    observe(coordinator, player, plan, layer, "presented")

    seen = []
    real = coordination.project

    def spy(*args, **kwargs):
        seen.append(kwargs["history"])
        return real(*args, **kwargs)

    monkeypatch.setattr(coordination, "project", spy)
    coordinator.advance()
    assert [row.assignment_id for row in seen[0].shown] == [layer.assignment_id]
    assert layer.assignment_id in {row.assignment_id for row in seen[0].selected}


def test_the_advance_reads_whole_what_the_planner_looks_up_by_layer(
        registry, scripted_scene_pass, monkeypatch):
    """A turn longer than a day keeps its pictures known, and a pause its held one."""
    setup_players(registry, count=1)
    publish_fixture_catalog(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000, media=True)
    held = SimpleNamespace(layer=SimpleNamespace(assignment_id="held-layer"))
    asked = []
    real = coordinator.actions.actions_in

    def spy(*args, **kwargs):
        asked.append(kwargs)
        raise RuntimeError("the arguments are what this test reads")

    monkeypatch.setattr(coordinator.actions, "actions_in", lambda conn, now: real(conn, now).model_copy(
        update={"pauses": (SimpleNamespace(held=(held,)),)}))
    monkeypatch.setattr(coordinator.shown, "wall_history_in", spy)
    coordinator.advance()
    assert (asked[-1]["named"], asked[-1]["whole_seconds"]) == (["held-layer"], DAY)
    monkeypatch.setattr(Runtime, "longest_turn_seconds", lambda self: 3 * DAY)
    coordinator.advance()
    assert asked[-1]["whole_seconds"] == 9 * DAY


def test_a_presented_report_racing_the_next_offer_still_counts_as_shown(
        registry, scripted_scene_pass):
    """A new revision is offered every cycle, so a Player's "presented" report often carries the
    revision before the latest: the photo still counts as shown, while the report is still
    refused as stale (the Player's cue to fetch the newer plan). Mutation probe: record nothing
    for a report against an earlier revision."""
    player = setup_players(registry, count=1)[0]
    publish_fixture_catalog(registry)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000, media=True)
    old = coordinator.delivery(player["player_id"], 1)["plan"]
    first, second = [layer for layer in old.layers if layer.presentation == "media"][:2]
    for _ in range(40):       # until the next cycle's layer is offered
        registry.clock.advance(15)
        coordinator.advance()
        if coordinator.delivery(player["player_id"], 1)["plan"].revision > old.revision:
            break
    assert coordinator.delivery(player["player_id"], 1)["plan"].revision > old.revision
    with pytest.raises(coordination.CoordinationError, match="stale_observation"):
        observe(coordinator, player, old, first, "presented")    # the Player's cue to renew
    assert [row["assignment_id"] for row in rows(registry, "shown_photos")] == [
        first.assignment_id]
    with pytest.raises(coordination.CoordinationError, match="stale_observation"):
        observe(coordinator, player, old, second, "failed")


def test_the_photos_a_frame_showed_last_in_a_scene_are_read_newest_first_across_passes(registry, store):
    """Decision 0056: a new pass does not empty them, and another Frame's, another Scene's and what was
    only offered are not among them. Mutation probe: read the current pass alone."""
    with registry.db.transaction() as conn:
        shown_now(store, conn,
                  showing("s-1", "first", start=NOW), showing("s-2", "second", start=NOW + 30),
                  showing("s-3", "first", start=NOW + 60, pass_number=2),
                  showing("s-4", "third", start=NOW + 90, pass_number=2),
                  showing("s-5", "elsewhere", start=NOW + 95, frame="frame-2"),
                  showing("s-6", "other-scene", start=NOW + 96, scene="other"))
        store.record_selected_in(conn, [showing("s-7", "offered", start=NOW + 120)], by="scheduler")
        found = store.last_shown_in(conn, ["frame-1", "frame-3"], ["scene", "other", "none"], limit=8)
        assert found == {("frame-1", "scene"): ("third", "first", "second"),
                         ("frame-1", "other"): ("other-scene",)}
        assert store.last_shown_in(conn, ["frame-1"], ["scene"], limit=2) == {
            ("frame-1", "scene"): ("third", "first")}
