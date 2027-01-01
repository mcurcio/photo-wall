"""Setting up a Frame by eye: its routes (decision 0048; a composition-root module like
display_setup_routes.py). One route per question; every answer is the whole SetupView, so the page never
asks twice:

| Method | Path | Body | Refusals |
|---|---|---|---|
| GET | /v1/operator/frames/{frame_id}/setup | | 404 unknown_frame |
| POST | /v1/operator/frames/{frame_id}/setup/open | SetupOpen | 409 frame_unbound, no_display, no_screen, session_open, trial_open, lamps_busy, too_light, no_sun, no_daylight |
| POST | /v1/operator/frames/{frame_id}/setup/answer | SetupAnswer | 410 setup_ended, 409 stale_sequence, lamps_busy, not_an_answer |
| POST | /v1/operator/frames/{frame_id}/setup/here | SetupHere | |
| POST | /v1/operator/frames/{frame_id}/setup/stop | SetupHere | |
| PUT | /v1/operator/frames/{frame_id}/setup/hold | HoldChange | 409 no_display, no_screen, setup_open |
| POST | /v1/operator/setup-steps/use | StepsChange | 409 steps_changed |
| POST | /v1/operator/setup-steps/go-back | StepsChange | 409 steps_changed |

The last two change the words every Frame's setup uses (decision 0066 §6), and answer the StepsView.
DisplayRefused answers {"error": code} (the handler `mount_display_routes` declares).
"""
from __future__ import annotations

from typing import Any, Final

from fastapi import Depends, FastAPI

from central.actor import Actor
from central.frame_setup.views import (
    HoldChange,
    SetupAnswer,
    SetupHere,
    SetupOpen,
    SetupView,
    StepsChange,
    StepsView,
)
from central.infra.frame_setup_store import PgFrameSetup
from central.infra.setup_file_store import PgSetupSteps
from central.operator_auth import OPERATOR_PREFIX
from contracts.models import Identifier

SETUP: Final = OPERATOR_PREFIX + "frames/{frame_id}/setup"
STEPS: Final = OPERATOR_PREFIX + "setup-steps"


def mount_frame_setup_routes(app: FastAPI, *, admin: Any, store: PgFrameSetup, steps: PgSetupSteps) -> None:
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
    def stop(frame_id: Identifier, request: SetupHere, by: Actor = Depends(admin)) -> SetupView:
        return store.stop(frame_id, request.sitting_id, by=by)

    @app.put(SETUP + "/hold", dependencies=[Depends(admin)], response_model=SetupView)
    def hold(frame_id: Identifier, request: HoldChange, by: Actor = Depends(admin)) -> SetupView:
        return store.hold(frame_id, request, by=by)

    @app.post(STEPS + "/use", dependencies=[Depends(admin)], response_model=StepsView)
    def use_steps(request: StepsChange, by: Actor = Depends(admin)) -> StepsView:
        return steps.use(request.number, by=by)

    @app.post(STEPS + "/go-back", dependencies=[Depends(admin)], response_model=StepsView)
    def go_back(request: StepsChange, by: Actor = Depends(admin)) -> StepsView:
        return steps.go_back(request.number, by=by)


__all__ = ["mount_frame_setup_routes"]
