"""Setting up a Frame by eye over PostgreSQL and its routes (decision 0048; migration 144): matches are
kept as they are made and every value is worked out again from them; one sitting a Frame, with a lease;
its drawing reaches the Pi's document and its lamps the hub's asks; Undo withdraws; a value typed by
hand wins until it is matched again; "just for now" ends by itself."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from uuid import uuid4

import pytest
from support.trial_bus import OUTPUT, documents_in
from test_position_history_store import AUTH, Node, _client, _see_display, _sql

from central.display_setup.daylight import sun_position
from central.displays.picture_history import PictureEntryKind, set_up_record
from central.displays.ports import DisplayRefused
from central.displays.views import CopyOutcome, PictureCopyRequest
from central.frame_lighting.paper_profiles import LUT_RECIPE_ID
from central.frame_setup.flow import Answer, Sitting, paper_light
from central.frame_setup.setup_file import built_in
from central.frame_setup.tools import Ask, StepId, ToolId
from central.frame_setup.views import HoldChange, SetupAnswer, SetupOpen, StepsView
from central.infra.daylight_model import DAYLIGHT_SOURCE
from central.infra.display_setup_store import PgDisplaySetup
from central.infra.display_store import PgPictureSessions, write_picture
from central.infra.frame_lighting_store import PgFrameLighting, PgHouseLock
from central.infra.frame_setup_store import PgFrameSetup
from central.infra.picture_columns import PICTURE_COLUMNS, stored_picture
from central.infra.room_light_store import PgRoomLights
from central.infra.setup_file_store import PgSetupFiles, PgSetupSteps
from central.infra.transactions import PgTransactions
from central.room_light.model import LightStated, ReportedLight, ReporterRef, TypedColour
from contracts.light_physics import luminance
from contracts.node_kept_pictures import KEPT_PICTURES_KEY, decode_kept_pictures
from contracts.node_picture import decode_picture_document, picture_document_key
from contracts.room_light import Dimmer

FRAME = "node-f0"
LAMPS = {"sofa": 60.0, "shelf": 30.0}           # each one's light on card 1 at full, lux


def _place() -> tuple[float, float]:
    """A place where it is night now, whenever this runs."""
    now = time.time()
    longitude = min(range(-180, 180, 15), key=lambda lon: sun_position(0.0, float(lon), now)[0])
    return 0.0, float(longitude)


class Evening:
    """A house at night with two dimmers, a display on the Frame, and a person who matches a card."""

    def __init__(self, registry):
        self.registry = registry
        self.frame = FRAME
        self.node = Node(registry)
        self.display = _see_display(registry)
        _sql(registry, "UPDATE outputs SET display_report='{\"current_mode\": [3840, 2160, 60000]}' WHERE display_id=%s",
             (self.display,))
        self.lights = PgRoomLights(registry.db, PgHouseLock())
        for name in LAMPS:
            self.lights.save_room_light(name, ReportedLight(name=name.title(), reporter=self._ref(name),
                                                            colour=TypedColour(kelvin=2700)), by="console")
        with _client(registry) as client:
            house = client.get("/v1/operator/house", headers=AUTH).json()
            latitude, longitude = _place()
            saved = client.put("/v1/operator/house", headers=AUTH, json={
                "time": {"zone": house["time"]["zone"], "place": {"latitude": latitude, "longitude": longitude}},
                "units": house["units"], "clock": house["clock"]})
            assert saved.status_code == 200, saved.text
        self.levels = {"sofa": 1.0, "shelf": 0.0}
        self.say(self.levels)
        self.sampled = 0
        self.store = PgFrameSetup(registry.db, registry, lighting=PgFrameLighting(LUT_RECIPE_ID),
                                  lamps_source="home-assistant", daylight_source=DAYLIGHT_SOURCE, daylight=self._sampled, files=PgSetupFiles(built_in()),
                                  version="0.99.0")

    @staticmethod
    def _ref(name: str) -> ReporterRef:
        return ReporterRef(source="home-assistant", address=f"light.{name}")

    def _sampled(self) -> None:
        self.sampled += 1

    def say(self, levels: dict[str, float]) -> None:
        for name, level in levels.items():
            self.lights.record_light_state(self._ref(name), LightStated(
                state=Dimmer(on=level > 0, brightness=level), colour=None))

    def row(self) -> dict:
        [row] = _sql(self.registry, "SELECT * FROM frame_setup_sittings WHERE frame_id=%s", (self.frame,))
        return row

    def sitting(self) -> Sitting:
        return Sitting.model_validate(self.row()["sitting"])

    def answer_for(self) -> Answer:
        sitting = self.sitting()
        levels = self.levels if sitting.lamps is None else sitting.lamps
        ask = sitting.ask
        if ask is Ask.PAD:
            card = sum(lux * levels.get(name, 0.0) for name, lux in LAMPS.items())
            return Answer(choice="brighter" if luminance(paper_light(sitting)) < card else "dimmer")
        return {
            Ask.FIRST: Answer(choice="anyway"), Ask.SETTINGS: Answer(choice="next"), Ask.PHOTO: Answer(choice="done"),
            Ask.TV_CHANGED: Answer(choice="no"), Ask.BLACK: Answer(choice="square", square=3),
            Ask.BLACK_STILL: Answer(choice="yes"), Ask.BAND: Answer(choice="even"), Ask.HOLDS: Answer(choice="same"),
            Ask.GREYS: Answer(choice="none"), Ask.DIFFERENCE: Answer(choice="good"),
            Ask.REACHES: Answer(choice="tick", lights=("sofa",)), Ask.HANG: Answer(choice="yes"),
            Ask.COLOUR: Answer(choice="same"), Ask.ALL_OFF: Answer(choice="no"),
            Ask.WHERE: Answer(choice="across"), Ask.COMPARE: Answer(choice="same"), Ask.NEXT: Answer(choice="next")}[ask]

    def press(self, view, answer: Answer | None = None):
        return self.store.answer(self.frame, SetupAnswer(
            sitting_id=view.sitting.sitting_id, sequence=view.sitting.sequence, answer=answer or self.answer_for()), by="console")

    def run(self, tool: ToolId, until=lambda view: False):
        view = self.store.open(self.frame, SetupOpen(tool=tool), by="console")
        for _ in range(200):
            if view.sitting is None or until(view):
                return view
            lamps = self.sitting().lamps
            self.say(self.levels if lamps is None else {**dict.fromkeys(LAMPS, 0.0), **lamps})
            view = self.press(view)
        raise AssertionError("never ends")

    def lighting(self) -> dict:
        return _sql(self.registry, "SELECT lighting FROM frames WHERE id=%s", (self.frame,))[0]["lighting"]


def _refused(call) -> tuple[str, int]:
    with pytest.raises(DisplayRefused) as refused:
        call()
    return refused.value.code, refused.value.status


def test_tonights_room_is_kept_and_the_frame_uses_it_at_once(registry):
    home = Evening(registry)
    view = home.run(ToolId.ROOM)
    assert view.ended.how == "done" and {tool.tool: tool.state for tool in view.tools}[ToolId.ROOM] == "done"
    assert view.next is ToolId.TV_SETTINGS, "the TV is still to be looked at"
    lights = {one["light"]: one for one in home.lighting()["lights"]}
    assert lights["sofa"]["lux"] == pytest.approx(60, rel=.06) and "shelf" not in lights
    [entry] = _sql(registry, "SELECT count(*) AS n FROM position_entries WHERE frame_id=%s AND kind='kept-set-up'", (FRAME,))
    assert entry["n"] >= 1
    rows = _sql(registry, "SELECT kind, created_by, tool, central_version, file_number FROM setup_matches ORDER BY at")
    assert {(row["tool"], row["central_version"], row["file_number"]) for row in rows} == {("room", "0.99.0", built_in().number)}
    assert rows[0]["kind"] == "state" and {row["created_by"] for row in rows} == {"console"}
    # The daylight nobody measures is now a light of this Frame, and was read at once.
    assert any(sensor.sensor.at.source == DAYLIGHT_SOURCE for sensor in home.lights.lights().sensors) and home.sampled


def test_each_light_is_stepped_by_the_hub_and_let_go_at_the_end(registry):
    home = Evening(registry)
    home.run(ToolId.ROOM)
    asks = PgDisplaySetup(registry.db)
    view = home.run(ToolId.LAMPS, until=lambda view: view.sitting.step.step is StepId.LAMP_WHERE)
    assert {(a.entity_id, a.on) for a in asks.lamp_asks_now().lamps} == {("light.sofa", True), ("light.shelf", False)}
    assert asks.lamp_asks_now().run == str(view.sitting.sitting_id)
    view = home.run(ToolId.LAMPS)
    assert view.ended.how == "matches" and [one for one in view.tools if one.tool is ToolId.LAMPS][0].state == "done"
    assert asks.lamp_asks_now().lamps == ()
    lux = {one["light"]: one["lux"] for one in home.lighting()["lights"]}
    assert lux["sofa"] == pytest.approx(60, rel=.06) and lux["shelf"] == pytest.approx(30, rel=.06)
    assert len(_sql(registry, "SELECT 1 FROM lamp_dimming")) >= 1


def test_an_answer_counts_once_and_only_for_the_ask_it_was_shown(registry):
    home = Evening(registry)
    view = home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")
    view = home.press(view)         # not after the TV's settings: this one anyway
    after = home.press(view, Answer(choice="patchy"))
    assert after.sitting.step.step is StepId.BAND_FIX
    assert _refused(lambda: home.press(view, Answer(choice="even"))) == ("stale_sequence", 409)
    assert _refused(lambda: home.press(after, Answer(choice="brighter"))) == ("not_an_answer", 409)
    other = home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")
    assert _refused(lambda: home.press(after, Answer(choice="next"))) == ("setup_ended", 410)
    assert home.store.stop(FRAME, other.sitting.sitting_id, by="console").sitting is None


def test_the_frame_shows_the_sittings_picture_and_an_answer_waits_for_it(registry):
    home = Evening(registry)
    view = home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")
    assert home.row()["drawing"] is None and view.sitting.shown, "words alone: the photos stay"
    view = home.press(view)
    assert not view.sitting.shown
    document = _document(home)
    assert document.test_pattern.pattern.value == "drawing"
    assert document.test_pattern.drawing == tuple(tuple(box) for box in home.row()["drawing"])
    assert _sql(registry, "SELECT 1 FROM picture_history WHERE kind='sent'") == []


def _document(home: Evening):
    with home.registry.db.transaction() as conn:
        return decode_picture_document(documents_in(conn, home.node.trials)[picture_document_key(OUTPUT)])


def test_the_open_page_keeps_it_open_and_a_closed_one_lets_go(registry):
    home = Evening(registry)
    view = home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")
    sitting = view.sitting.sitting_id
    before = home.row()["lease_until"]
    assert home.store.here(FRAME, sitting, by="console").sitting is not None
    assert home.row()["lease_until"] == before, "nothing is written each second"
    _sql(registry, "UPDATE frame_setup_sittings SET lease_until=lease_until-100, asked_at=asked_at-300")
    ask = home.row()["ask"]
    home.store.here(FRAME, sitting, by="console")
    assert home.row()["lease_until"] > before - 1 and home.row()["ask"] == ask + 1
    _sql(registry, "UPDATE frame_setup_sittings SET lease_until=1")
    assert home.store.here(FRAME, sitting, by="console").sitting is None
    assert _refused(lambda: home.press(view, Answer(choice="even"))) == ("setup_ended", 410)


def test_undo_withdraws_the_light_and_its_value(registry):
    home = Evening(registry)
    home.run(ToolId.ROOM)
    view = home.run(ToolId.LAMPS, until=lambda view: view.sitting.step.step in (StepId.LAMP_NEXT, StepId.LAMP_LAST))
    undone = home.press(view, Answer(choice="undo"))
    assert undone.sitting.step.step is StepId.LAMP_WHERE
    rows = _sql(registry, "SELECT withdrawn_by FROM setup_matches WHERE kind='light'")
    assert rows and {row["withdrawn_by"] for row in rows} == {"console"}


def test_setup_and_the_other_live_editors_never_share_a_frame(registry):
    home = Evening(registry)
    view = home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")
    sessions = PgPictureSessions(registry.db)
    assert _refused(lambda: sessions.begin_picture(FRAME, by="console")) == ("setup_open", 409)
    home.store.stop(FRAME, view.sitting.sitting_id, by="console")
    sessions.begin_picture(FRAME, by="console")
    assert _refused(lambda: home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")) == ("session_open", 409)


def test_just_for_now_lasts_until_the_next_sunrise_or_sunset(registry):
    home = Evening(registry)
    view = home.store.hold(FRAME, HoldChange(brighter=1, warmer=-1), by="console")
    assert view.hold is not None and 60 < view.hold.until - time.time() < 13 * 3600
    ended = home.store.hold(FRAME, HoldChange(brighter=0, warmer=0), by="console")
    assert ended.hold is None and _sql(registry, "SELECT 1 FROM frame_holds") == []


def test_the_routes_answer_the_whole_setup(registry):
    Evening(registry)
    path = f"/v1/operator/frames/{FRAME}/setup"
    with _client(registry) as client:
        view = client.get(path, headers=AUTH)
        assert view.status_code == 200 and view.json()["next"] == "tv-settings"
        assert client.get("/v1/operator/frames/nobody/setup", headers=AUTH).status_code == 404
        opened = client.post(path + "/open", headers=AUTH, json={"tool": "daylight"})
        assert (opened.status_code, opened.json()) == (409, {"error": "no_sun"})
        opened = client.post(path + "/open", headers=AUTH, json={"tool": "tv-settings"}).json()
        body = {"sitting_id": opened["sitting"]["sitting_id"]}
        assert client.post(path + "/here", headers=AUTH, json=body).json()["sitting"]["step"]["step"] == "tv-settings"
        assert client.post(path + "/stop", headers=AUTH, json=body).json()["ended"]["how"] == "stopped"
        assert client.put(path + "/hold", headers=AUTH, json={"brighter": 3, "warmer": 0}).status_code == 422
        gone = client.post(path + "/answer", headers=AUTH, json={
            "sitting_id": str(uuid4()), "sequence": 1, "answer": {"choice": "next"}})
        assert (gone.status_code, gone.json()) == (410, {"error": "setup_ended"})


def _second_frame(home: Evening) -> None:
    """The house's other Frame, with a display of its own; `home` stands at it from now on."""
    display = _see_display(home.registry, "node-f1")
    _sql(home.registry, "UPDATE outputs SET display_report='{\"current_mode\": [3840, 2160, 60000]}' WHERE display_id=%s", (display,))
    home.frame = "node-f1"


def _shelf_dims(home: Evening, low: float) -> None:
    """The shelf's low match says it gives `low` of its light at the level it was asked for."""
    [row] = _sql(home.registry, "SELECT match_id, seen FROM setup_matches WHERE frame_id=%s AND kind='light' AND "
                                "seen->'low'='true' AND withdrawn_at IS NULL", (home.frame,))
    seen = row["seen"]
    seen["cards"][0]["drive"] = [round(value * low) for value in seen["cards"][0]["drive"]]
    _sql(home.registry, "UPDATE setup_matches SET seen=%s WHERE match_id=%s", (json.dumps(seen), row["match_id"]))


def _powers(registry) -> dict[str, float]:
    return {row["light_id"]: row["power"] for row in _sql(registry, "SELECT light_id, power FROM lamp_dimming")}


def test_a_bulbs_dimming_is_one_fact_of_the_house_and_every_frame_follows_the_newest_finding(registry):
    home = Evening(registry)
    home.levels = {"sofa": .5, "shelf": 0.0}
    for tool in (ToolId.ROOM, ToolId.LAMPS):
        home.run(tool)
    first, lights = _powers(registry), home.lighting()["lights"]
    assert set(first) == set(LAMPS) and first["sofa"] == first["shelf"], "one kind of bulb, both lights"
    _second_frame(home)
    for tool in (ToolId.ROOM, ToolId.LAMPS):
        home.run(tool)
    assert _powers(registry) == pytest.approx(first, rel=.1), "the second Frame takes nothing away"
    _shelf_dims(home, .6)
    home.run(ToolId.ROOM)
    newer = _powers(registry)
    assert newer["sofa"] == newer["shelf"] > first["sofa"] * 1.2
    home.frame = FRAME
    assert [one["light"] for one in home.lighting()["lights"]] == [one["light"] for one in lights]
    home.run(ToolId.ROOM)
    assert _powers(registry) == newer, "the first Frame's older finding does not come back"


def test_a_stop_is_not_undone_by_an_answer_on_its_way(registry):
    home = Evening(registry)
    view = home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")
    said: list[tuple[str, int]] = []
    with registry.db.transaction() as stopping:
        stopping.execute("DELETE FROM frame_setup_sittings WHERE frame_id=%s", (FRAME,))
        answering = threading.Thread(target=lambda: said.append(_refused(lambda: home.press(view, Answer(choice="even")))))
        answering.start()
        time.sleep(.3)
    answering.join(10)
    assert said == [("setup_ended", 410)] and _sql(registry, "SELECT 1 FROM frame_setup_sittings") == []


def test_a_part_opened_over_the_lamps_steps_keeps_how_they_were_and_lets_them_go(registry):
    home = Evening(registry)
    home.run(ToolId.ROOM)
    home.run(ToolId.LAMPS, until=lambda view: view.sitting.step.step is StepId.LAMP_WHERE and home.sitting().light == "shelf")
    assert home.sitting().began == {"sofa": 1.0, "shelf": 0.0}
    home.store.open(FRAME, SetupOpen(tool=ToolId.ROOM), by="console")
    assert home.sitting().began == {"sofa": 1.0, "shelf": 0.0} and home.row()["lamp_asks"] is None


def test_one_part_at_a_time_reads_the_houses_lamps(registry):
    home = Evening(registry)
    home.run(ToolId.ROOM, until=lambda view: view.sitting.step.step is StepId.ROOM)
    assert home.row()["lamp_asks"] is None, "matched by the lamps as they are"
    assert _refused(lambda: PgDisplaySetup(registry.db).open_run(FRAME, uuid4(), (), by="console")) == ("lamps_busy", 409)
    _second_frame(home)
    assert _refused(lambda: home.run(ToolId.ROOM)) == ("lamps_busy", 409)


def test_the_open_page_never_makes_an_answer_late_and_a_display_that_left_ends_the_part(registry):
    home = Evening(registry)
    view = home.run(ToolId.HOLDS, until=lambda view: view.sitting.step.step is StepId.HOLDS)
    _sql(registry, "UPDATE frame_setup_sittings SET sitting=jsonb_set(sitting, '{phase_at}', '1')")
    turned = home.store.here(FRAME, view.sitting.sitting_id, by="console")
    assert home.sitting().bright != Sitting.model_validate(home.row()["sitting"] | {"bright": view.sitting is None}).bright
    assert turned.sitting.sequence == view.sitting.sequence
    _sql(registry, "UPDATE outputs SET display_report='{}'")
    assert home.store.view(FRAME).display_name is None and home.store.view(FRAME).sitting is None
    assert home.store.stop(FRAME, uuid4(), by="console").display_name is None
    _sql(registry, "UPDATE outputs SET display_id=NULL")
    assert home.store.here(FRAME, view.sitting.sitting_id, by="console").sitting is None
    assert _sql(registry, "SELECT 1 FROM frame_setup_sittings") == []


def test_what_would_change_the_picture_under_a_part_waits(registry):
    home = Evening(registry)
    home.store.open(FRAME, SetupOpen(tool=ToolId.GREY_BAND), by="console")
    assert _refused(lambda: home.store.hold(FRAME, HoldChange(brighter=1, warmer=0), by="console")) == ("setup_open", 409)
    _second_frame(home)
    [copied] = PgPictureSessions(registry.db).copy_picture("node-f1", PictureCopyRequest(to_frames=(FRAME,)), by="console")
    assert copied.outcome is CopyOutcome.SESSION_OPEN


def test_before_shows_the_photo_with_nothing_set_up_and_after_brings_it_back(registry):
    home = Evening(registry)
    _sql(registry, "UPDATE outputs SET display_identity=%s", (json.dumps({"maker": "SAM", "product": 1, "name": "TV", "serial": "1"}),))
    home.run(ToolId.ROOM)
    kept = _document(home)
    view = home.run(ToolId.DIFFERENCE, until=lambda view: view.sitting.step.step is StepId.DIFFERENCE)
    view = home.press(view, Answer(choice="warmer"))
    trimmed = _document(home)
    assert trimmed.software.colour_temperature_kelvin == kept.software.colour_temperature_kelvin - 200
    view = home.press(view, Answer(choice="swap"))
    before = _document(home)
    assert before.software.colour_temperature_kelvin == kept.software.colour_temperature_kelvin
    assert before.light.matched_lux < trimmed.light.matched_lux and before.test_pattern is None
    assert _trying(home) is not None, "the Pi shows it in place of the picture it keeps"
    view = home.press(view, Answer(choice="swap"))
    assert _document(home).light == trimmed.light and _trying(home) is None
    home.press(view, Answer(choice="swap"))
    _sql(registry, "UPDATE frame_setup_sittings SET lease_until=1")
    assert _document(home).light == trimmed.light, "a page that went away leaves nothing behind"


def _trying(home: Evening) -> int | None:
    with home.registry.db.transaction() as conn:
        kept = decode_kept_pictures(documents_in(conn, home.node.trials)[KEPT_PICTURES_KEY])
    return kept.displays[0].trying


def test_a_trim_asks_for_as_many_steps_as_were_pressed_and_keeps_what_was_typed(registry):
    home = Evening(registry)
    home.run(ToolId.ROOM)
    _sql(registry, "UPDATE displays SET gamma_tenths=24")
    view = home.run(ToolId.SHADOWS, until=lambda view: view.sitting.step.step is StepId.SHADOWS)
    for _ in range(2):
        view = home.press(view, Answer(choice="lighter"))
    home.press(view, Answer(choice="right"))
    assert _document(home).software.gamma_tenths == 22


def test_a_signal_black_tries_is_the_sittings_own_and_goes_with_it(registry):
    home = Evening(registry)
    _sql(registry, "UPDATE outputs SET display_identity=%s", (json.dumps({"maker": "SAM", "product": 1, "name": "TV", "serial": "1"}),))
    stored = lambda: _sql(registry, "SELECT signal_range FROM displays")[0]["signal_range"]   # noqa: E731
    was = stored()
    view = home.run(ToolId.BLACK, until=lambda view: view.sitting.step.step is StepId.BLACK)
    assert _document(home).signal_range.value == "full" and stored() == was == "auto" and _trying(home) is not None
    home.store.stop(FRAME, view.sitting.sitting_id, by="console")
    assert _document(home).signal_range.value == "auto" and _trying(home) is None
    home.run(ToolId.BLACK, until=lambda view: view.sitting.step.step is StepId.BLACK)
    _sql(registry, "UPDATE frame_setup_sittings SET lease_until=1")
    assert _document(home).signal_range.value == "auto", "a page that went away leaves the TV as it was"
    home.run(ToolId.BLACK)
    assert stored() == _document(home).signal_range.value == "full"


def test_a_number_typed_after_a_trim_outlives_the_next_match_of_the_room(registry):
    home = Evening(registry)
    home.run(ToolId.ROOM)
    view = home.run(ToolId.DIFFERENCE, until=lambda view: view.sitting.step.step is StepId.DIFFERENCE)
    home.press(home.press(view, Answer(choice="warmer")), Answer(choice="good"))
    with registry.db.transaction() as conn:
        [row] = conn.execute(f"SELECT d.id, {PICTURE_COLUMNS} FROM displays d").fetchall()  # noqa: S608
        before = stored_picture(row)
        after = replace(before, software=replace(before.software, colour_temperature_kelvin=5000))
        write_picture(conn, row["id"], replace(set_up_record(after), kind=PictureEntryKind.KEPT_DONE), by="console")
    home.run(ToolId.ROOM)
    assert _document(home).software.colour_temperature_kelvin == 5000


def test_an_ending_says_what_it_means_and_where_it_leads(registry):
    home = Evening(registry)
    view = home.run(ToolId.ROOM)
    assert (view.ended.words, view.ended.next) == (built_in().endings["done"], None)
    view = home.run(ToolId.DIFFERENCE, until=lambda view: view.sitting.step.step is StepId.DIFFERENCE)
    view = home.press(view, Answer(choice="more"))
    assert view.ended.next is ToolId.LAMPS and built_in().endings["first-evening"] not in view.ended.words


# ---- The setup file ----

def _find(registry, number: int, **over) -> None:
    """The media worker's look found this file."""
    document = {"number": number, "news": f"News of {number}.", **over}
    with PgTransactions(registry.db).begin() as tx:
        PgSetupFiles(built_in()).found_within(tx, document, etag='"x"', now=100.0 + number)


def _named(name: str) -> dict:
    return {"tools": {"black": {"name": name, "about": "Look."}}}


def _black(view) -> str:
    return next(tool.name for tool in view.tools if tool.tool is ToolId.BLACK)


def test_newer_steps_are_offered_taken_and_undone_at_every_frame(registry):
    home, own = Evening(registry), built_in().number
    steps = PgSetupSteps(registry.db, PgSetupFiles(built_in()))
    was = _black(home.store.view(FRAME))
    assert home.store.view(FRAME).steps.newer is None
    _find(registry, own + 1, **_named("Darkest"))
    offered = home.store.view(FRAME)
    assert _black(offered) == was and (offered.steps.number, offered.steps.since) == (own, None), "found is not used"
    assert (offered.steps.newer.number, offered.steps.newer.news, offered.steps.newer.partly) == (own + 1, f"News of {own + 1}.", False)
    assert _refused(lambda: steps.use(own + 2, by="console")) == ("steps_changed", 409)
    taken = steps.use(own + 1, by="console")
    assert taken == steps.use(own + 1, by="console") and taken.number == own + 1 and taken.since and taken.newer is None
    assert len(_sql(registry, "SELECT 1 AS x FROM setup_file_uses")) == 1, "pressed twice, once"
    assert _black(home.store.view(FRAME)) == "Darkest"

    _find(registry, own + 2, **_named("Darker still"), steps={"sun-dial": {}})
    assert home.store.view(FRAME).steps.newer.partly
    steps.use(own + 2, by="console")
    assert _refused(lambda: steps.go_back(own + 1, by="console")) == ("steps_changed", 409)
    assert steps.go_back(own + 2, by="console").number == own + 1
    assert _black(home.store.view(FRAME)) == "Darkest"
    back = steps.go_back(own + 1, by="console")
    assert (back.number, back.since, back.newer.number) == (own, None, own + 2), "it is offered again"
    assert _black(home.store.view(FRAME)) == was
    assert _refused(lambda: steps.go_back(own, by="console")) == ("steps_changed", 409), "the built-in steps stay"


def test_an_upgrade_with_a_higher_number_wins_over_the_steps_taken(registry):
    home, own = Evening(registry), built_in().number
    _find(registry, own + 1, **_named("Darkest"))
    PgSetupSteps(registry.db, PgSetupFiles(built_in())).use(own + 1, by="console")
    upgraded = PgSetupFiles(built_in().model_copy(update={"number": own + 1}))
    with registry.db.read_snapshot() as conn:
        assert upgraded.in_use_in(conn).tools == built_in().tools
        assert upgraded.view_in(conn) == StepsView(number=own + 1, since=None, newer=None)
    assert _black(home.store.view(FRAME)) == "Darkest"


def test_a_file_that_says_nothing_new_is_not_offered(registry):
    home = Evening(registry)
    _find(registry, built_in().number + 1)
    assert home.store.view(FRAME).steps.newer is None


def test_an_open_tool_keeps_its_words_and_its_matches_say_which(registry):
    home, own = Evening(registry), built_in().number
    steps = PgSetupSteps(registry.db, PgSetupFiles(built_in()))
    title = built_in().steps[StepId.BAND].title
    band = built_in().steps[StepId.BAND].model_dump(mode="json")
    _find(registry, own + 1, steps={"band": {**band, "title": "Is it even?"}})
    view = home.run(ToolId.GREY_BAND, until=lambda view: view.sitting.step.step is StepId.BAND)
    steps.use(own + 1, by="console")
    here = home.store.here(FRAME, view.sitting.sitting_id, by="console")
    assert here.sitting.step.title == title and here.steps.number == own + 1
    assert home.press(here).sitting is None
    assert {row["file_number"] for row in _sql(registry, "SELECT file_number FROM setup_matches WHERE kind='steady' OR tool='grey-band'")} == {own}
    view = home.run(ToolId.GREY_BAND, until=lambda view: view.sitting.step.step is StepId.BAND)
    assert view.sitting.step.title == "Is it even?"
    steps.go_back(own + 1, by="console")
    assert home.store.here(FRAME, view.sitting.sitting_id, by="console").sitting.step.title == "Is it even?"
    home.press(view)
    assert own + 1 in {row["file_number"] for row in _sql(registry, "SELECT file_number FROM setup_matches")}


def test_the_two_routes_answer_the_steps_and_refuse_by_name(registry):
    own = built_in().number
    _find(registry, own + 1, **_named("Darkest"))
    with _client(registry) as client:
        assert client.post("/v1/operator/setup-steps/use", json={"number": own + 1}).status_code == 401
        taken = client.post("/v1/operator/setup-steps/use", headers=AUTH, json={"number": own + 1})
        assert taken.status_code == 200 and taken.json()["number"] == own + 1
        again = client.post("/v1/operator/setup-steps/go-back", headers=AUTH, json={"number": own})
        assert (again.status_code, again.json()) == (409, {"error": "steps_changed"})
        assert client.post("/v1/operator/setup-steps/go-back", headers=AUTH, json={"number": own + 1}).json()["number"] == own
