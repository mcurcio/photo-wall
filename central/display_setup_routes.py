"""Display setup's routes (decision 0041 §7; a composition-root module like display_routes.py). One
route per question:

| Method | Path | Body | Answer | Refusals |
|---|---|---|---|---|
| GET | /v1/operator/frames/{frame_id}/display-setup | | DisplaySetupView | 404 unknown_frame |
| POST | /v1/operator/frames/{frame_id}/display-setup/runs | RunRequest | 201 RunStarted | 404 unknown_frame, 409 no_display, session_not_live, run_open, lamps_busy |
| POST | /v1/operator/display-setup/runs/{run_id}/stop | | 204 | |
| POST | /v1/operator/display-setup/runs/{run_id}/keep | KeepRequest | 204 | 404 unknown_run, 409 run_not_waiting |
| POST | /v1/operator/display-setup/runs/{run_id}/revert | | 204 | |
| POST | /v1/operator/frames/{frame_id}/display-setup/by-eye | ByEyeRequest | 204 | 404 unknown_frame, 409 no_display |

The picture itself changes only through the picture session (display_routes.py): a run edits it as
the Picture tab does, and the person's Done or Revert there keeps or puts back what it set. Keep is
sent after Done, Revert after the session's Revert. DisplayRefused answers {"error": code} (the
handler `mount_display_routes` declares).
"""
from __future__ import annotations

from typing import Any, Final
from uuid import UUID

from fastapi import Depends, FastAPI
from fastapi.responses import Response

from central.actor import Actor
from central.display_setup.model import Against, How
from central.display_setup.views import (
    ByEyeRequest,
    DisplaySetupView,
    KeepRequest,
    RunRequest,
    RunStarted,
)
from central.displays.ports import DisplayRefused
from central.infra.display_setup_ports import DisplaySetupRunner
from central.infra.display_setup_store import PgDisplaySetup
from central.operator_auth import OPERATOR_PREFIX
from contracts.models import Identifier

FRAMES: Final = OPERATOR_PREFIX + "frames/"
RUNS: Final = OPERATOR_PREFIX + "display-setup/runs/"


def mount_display_setup_routes(app: FastAPI, *, admin: Any, store: PgDisplaySetup,
                               runner: DisplaySetupRunner) -> None:
    @app.get(FRAMES + "{frame_id}/display-setup", dependencies=[Depends(admin)], response_model=DisplaySetupView)
    def display_setup(frame_id: Identifier) -> DisplaySetupView:
        return store.view(frame_id)

    @app.post(FRAMES + "{frame_id}/display-setup/runs", dependencies=[Depends(admin)], status_code=201,
              response_model=RunStarted)
    def start_run(frame_id: Identifier, request: RunRequest, by: Actor = Depends(admin)) -> RunStarted:
        return RunStarted(run_id=runner.start(frame_id, request.session_id, request.card_cells, by=by))

    @app.post(RUNS + "{run_id}/stop", dependencies=[Depends(admin)], status_code=204, response_class=Response)
    def stop_run(run_id: UUID) -> Response:
        runner.stop(run_id)
        return Response(status_code=204)

    @app.post(RUNS + "{run_id}/keep", dependencies=[Depends(admin)], status_code=204, response_class=Response)
    def keep_run(run_id: UUID, request: KeepRequest) -> Response:
        store.keep(run_id, shadows_judged=request.shadows_judged)
        return Response(status_code=204)

    @app.post(RUNS + "{run_id}/revert", dependencies=[Depends(admin)], status_code=204, response_class=Response)
    def revert_run(run_id: UUID) -> Response:
        store.end(run_id, "reverted")
        return Response(status_code=204)

    @app.post(FRAMES + "{frame_id}/display-setup/by-eye", dependencies=[Depends(admin)], status_code=204,
              response_class=Response)
    def by_eye(frame_id: Identifier, request: ByEyeRequest) -> Response:
        display_id = store.view(frame_id).display_id
        if display_id is None:
            raise DisplayRefused("no_display", 409)
        for part in request.parts:
            store.record(display_id, part, How.BY_EYE, Against.PERSON)
        return Response(status_code=204)


__all__ = ["mount_display_setup_routes"]
