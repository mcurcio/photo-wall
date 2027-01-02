"""Setting up a Frame by eye: its routes (decision 0048; a composition-root module like
display_setup_routes.py). One route per question; every answer is the whole SetupView, so the page never
asks twice:

| Method | Path | Body | Refusals |
|---|---|---|---|
| GET | /v1/operator/frames/{frame_id}/setup | | 404 unknown_frame |
| POST | /v1/operator/frames/{frame_id}/setup/open | SetupOpen | 409 frame_unbound, no_display, no_screen, session_open, trial_open, lamps_busy, too_light, no_sun, no_daylight |
| POST | /v1/operator/frames/{frame_id}/setup/answer | SetupAnswer | 410 setup_ended, 409 stale_sequence, lamps_busy, not_an_answer |
| POST | /v1/operator/frames/{frame_id}/setup/here | SetupHere | |
| POST | /v1/operator/frames/{frame_id}/setup/stop | SetupStop | |
| PUT | /v1/operator/frames/{frame_id}/setup/said | SettingSaid | 409 no_display, not_an_answer |
| PUT | /v1/operator/frames/{frame_id}/setup/hold | HoldChange | 409 no_display, no_screen, setup_open |
| PUT | /v1/operator/frames/{frame_id}/setup/light-changes | LightChangesChange | |

DisplayRefused answers {"error": code} (the handler `mount_display_routes` declares).
"""
from __future__ import annotations

from typing import Any, Final

from fastapi import Depends, FastAPI

from central.actor import Actor
from central.frame_setup.views import (
    HoldChange,
    LightChangesChange,
    SettingSaid,
    SetupAnswer,
    SetupHere,
    SetupOpen,
    SetupStop,
    SetupView,
)
from central.infra.frame_setup_store import PgFrameSetup
from central.operator_auth import OPERATOR_PREFIX
from contracts.models import Identifier

SETUP: Final = OPERATOR_PREFIX + "frames/{frame_id}/setup"


def mount_frame_setup_routes(app: FastAPI, *, admin: Any, store: PgFrameSetup) -> None:
    @app.get(SETUP, dependencies=[Depends(admin)], response_model=SetupView)
    def setup(frame_id: Identifier) -> SetupView:
        return store.view(frame_id)

    @app.post(SETUP + "/open", dependencies=[Depends(admin)], response_model=SetupView)
    def open_tool(frame_id: Identifier, request: SetupOpen, by: Actor = Depends(admin)) -> SetupView:
        return store.open(frame_id, request, by=by)

    @app.post(SETUP + "/answer", dependencies=[Depends(admin)], response_model=SetupView)
    def answer(frame_id: Identifier, request: SetupAnswer, by: Actor = Depends(admin)) -> SetupView:
        return store.answer(frame_id, request, by=by)

    @app.post(SETUP + "/here", dependencies=[Depends(admin)], response_model=SetupView)
    def here(frame_id: Identifier, request: SetupHere, by: Actor = Depends(admin)) -> SetupView:
        return store.here(frame_id, request.sitting_id, by=by)

    @app.post(SETUP + "/stop", dependencies=[Depends(admin)], response_model=SetupView)
    def stop(frame_id: Identifier, request: SetupStop, by: Actor = Depends(admin)) -> SetupView:
        return store.stop(frame_id, request.sitting_id, left=request.left, by=by)

    @app.put(SETUP + "/said", dependencies=[Depends(admin)], response_model=SetupView)
    def said(frame_id: Identifier, request: SettingSaid, by: Actor = Depends(admin)) -> SetupView:
        return store.say(frame_id, request.control, request.said, by=by)

    @app.put(SETUP + "/hold", dependencies=[Depends(admin)], response_model=SetupView)
    def hold(frame_id: Identifier, request: HoldChange, by: Actor = Depends(admin)) -> SetupView:
        return store.hold(frame_id, request, by=by)

    @app.put(SETUP + "/light-changes", dependencies=[Depends(admin)], response_model=SetupView)
    def light_changes(frame_id: Identifier, request: LightChangesChange, by: Actor = Depends(admin)) -> SetupView:
        return store.choose_light_changes(frame_id, request, by=by)


__all__ = ["mount_frame_setup_routes"]
