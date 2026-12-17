"""Display setup's repository and routes (decision 0041; migration 142): a run opens only for the
Frame's live session and one at a time, the house's facts are kept as soon as the measured steps end,
the Display's records only at Keep, the lamp asks Central's hub serves, a run left open by a stopped
Central is failed, and the correction is an edit of the live session like any other."""
from __future__ import annotations

from uuid import uuid4

from test_position_history_store import AUTH, Node, _client, _see_display, _sql

from central.display_setup.model import ASK_LEVELS, Against, Found, How, LampTable, RunState, Step, StepState
from central.display_setup.run import RunResult
from central.displays.ports import DisplayRefused
from central.infra.central_state import PgCentralStateReads
from central.infra.display_setup_store import PgDisplaySetup
from central.infra.display_store import PgPictureSessions
from contracts.display_correction import IDENTITY_CORRECTION, correction_wire

FRAME = "node-f0"


def _open(registry):
    Node(registry)
    display = _see_display(registry)
    session = PgPictureSessions(registry.db).begin_picture(FRAME, by="console")
    store = PgDisplaySetup(registry.db)
    return store, display, session, store.open_run(FRAME, session.session_id, (0, 1, 24, 25), by="console")


def _refused(call) -> str:
    try:
        call()
    except DisplayRefused as refused:
        return refused.code
    raise AssertionError("not refused")


def test_a_run_opens_only_in_the_frames_live_session_and_one_at_a_time(registry):
    store, _display, session, opened = _open(registry)
    assert _refused(lambda: store.open_run(FRAME, uuid4(), (0,), by="console")) == "run_open"
    store.end(opened.run_id, "stopped")
    assert _refused(lambda: store.open_run(FRAME, uuid4(), (0,), by="console")) == "session_not_live"
    assert _refused(lambda: store.open_run("nobody", session.session_id, (0,), by="console")) == "unknown_frame"
    again = store.open_run(FRAME, session.session_id, (0,), by="console")
    view = store.view(FRAME)
    assert view.run is not None and view.run.run_id == again.run_id and view.run.state == "running"
    assert [step.state for step in view.run.steps] == ["waiting"] * len(view.run.steps)


def test_the_house_is_kept_at_once_and_the_display_only_at_keep(registry):
    store, display, _session, opened = _open(registry)
    result = RunResult(state=RunState.WAITING_FOR_PERSON)
    table = LampTable("lamp", ASK_LEVELS, tuple((y, y, y) for y in (0.0, 10.0, 20.0, 30.0, 40.0)), 0.01, 0.02)
    result.lamp_tables["lamp"] = table
    result.found["lamp:lamp"] = Found(How.MEASURED, Against.GREY_CARD, 0.02, opened.run_id, 1.0)
    result.found["tone"] = Found(How.MEASURED, Against.GREY_CARD, 0.004, opened.run_id, 1.0, "no-correction")
    result.steps[Step.TONE] = result.steps[Step.TONE].__class__(Step.TONE, StepState.DONE, "no-correction")
    store.progress(opened.run_id, result)
    assert store.lamp_tables(FRAME) == {"lamp": table}
    assert set(store.found(display)) == {"lamp:lamp"}
    view = store.view(FRAME)
    assert view.run is not None and view.run.state == "waiting-for-person"
    assert view.status.lamps_learned == 1 and view.status.how == "not-set-up"
    store.keep(opened.run_id)
    found = store.found(display)
    assert set(found) == {"lamp:lamp", "tone", "shadows"} and found["shadows"].how is How.BY_EYE
    status = store.view(FRAME).status
    assert (status.how, status.display_corrected) == ("measured", False)
    assert _refused(lambda: store.keep(opened.run_id)) == "run_not_waiting"


def test_central_serves_the_open_runs_lamp_asks_and_none_after(registry):
    store, _display, _session, opened = _open(registry)
    assert store.lamp_asks_now().lamps == ()
    store.set_lamp_asks(opened.run_id, {"light.lamp": 50.0, "light.overheads": 0.0})
    asks = PgCentralStateReads.lamp_asks(_reads(registry))
    assert asks.run == str(opened.run_id)
    assert [(a.entity_id, a.on, a.brightness_percent) for a in asks.lamps] == [
        ("light.lamp", True, 50), ("light.overheads", False, None)]
    store.end(opened.run_id, "stopped")
    assert store.lamp_asks_now().lamps == ()


def _reads(registry):
    reads = object.__new__(PgCentralStateReads)
    reads._display_setup = PgDisplaySetup(registry.db)   # only the lamp asks are read here
    return reads


def test_a_run_left_open_is_failed_at_the_next_start(registry):
    store, _display, _session, opened = _open(registry)
    assert store.fail_orphans() == 1
    run = store.run(opened.run_id)
    assert run is not None and (run.state, run.failure) == ("failed", "central_stopped")


def test_the_correction_is_a_live_session_edit_and_a_bad_one_is_refused(registry):
    _store, display, session, _opened = _open(registry)
    wire = correction_wire(IDENTITY_CORRECTION)
    tone = [list(curve) for curve in wire["tone"]]
    tone[0][16] = 33000
    with _client(registry) as client:
        path = f"/v1/operator/picture-sessions/{session.session_id}/correction-edits"
        good = client.post(path, headers=AUTH, json={"tone": tone, "matrix": wire["matrix"],
                                                     "expected_sequence": session.sequence})
        assert good.status_code == 200, good.text
        falling = [list(curve) for curve in wire["tone"]]
        falling[1][5] = 0
        bad = client.post(path, headers=AUTH, json={"tone": falling, "matrix": wire["matrix"],
                                                    "expected_sequence": good.json()["sequence"]})
        assert (bad.status_code, bad.json()) == (422, {"error": "out_of_range"})
        view = client.get(f"/v1/operator/frames/{FRAME}/display-setup", headers=AUTH)
        assert view.status_code == 200 and view.json()["display_id"] == str(display)
    [row] = _sql(registry, "SELECT picture_session FROM displays WHERE id=%s", (display,))
    assert row["picture_session"]["draft"]["correction"]["tone"][0][16] == 33000
