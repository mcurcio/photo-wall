"""The operator's routes for a Node's own show (decision 0063; a composition-root module like
power_routes.py). OwnShowRefused answers {"error": code} at its status.

| Method | Path | Body | Answer | Refusals |
|---|---|---|---|---|
| GET | /v1/operator/node/devices/{device_id}/own-show | | OwnShowView | 404 unknown-node |
| PUT | the same | OwnShowChoice | OwnShowView | 404 unknown-node, 422 unknown-source |
| DELETE | the same | | OwnShowView | 404 unknown-node |
"""
from __future__ import annotations

from typing import Any, Final

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from central.actor import Actor
from central.own_shows.model import OwnShowChoice, OwnShowRefused, OwnShowView
from central.own_shows.ports import OwnShows
from contracts.identifiers import Identifier

OWN_SHOW_PATH: Final = "/v1/operator/node/devices/{device_id}/own-show"


def mount_own_show_routes(app: FastAPI, *, admin: Any, shows: OwnShows) -> None:
    @app.exception_handler(OwnShowRefused)
    async def refused(request: Request, exc: OwnShowRefused) -> JSONResponse:
        return JSONResponse({"error": exc.code}, status_code=exc.status)

    @app.get(OWN_SHOW_PATH, dependencies=[Depends(admin)], response_model=OwnShowView)
    def own_show(device_id: Identifier) -> OwnShowView:
        return shows.own_show(device_id)

    @app.put(OWN_SHOW_PATH, response_model=OwnShowView)
    def keep(device_id: Identifier, choice: OwnShowChoice, by: Actor = Depends(admin)) -> OwnShowView:
        return shows.keep(device_id, choice, by=by)

    @app.delete(OWN_SHOW_PATH, dependencies=[Depends(admin)], response_model=OwnShowView)
    def stop(device_id: Identifier) -> OwnShowView:
        return shows.stop(device_id)


__all__ = ["OWN_SHOW_PATH", "mount_own_show_routes"]
