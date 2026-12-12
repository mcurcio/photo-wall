"""The wall actions' routes (decision 0036, As built: slice 3; a composition-root module like
home_routes.py). Every write is an everyday action: it asks for `operate`, carries the console's
`request_id` (a double tap is one action) and is recorded under the 0035 actor. The list's read asks
`admin` (read).

| Method | Path | Body | Answer |
|---|---|---|---|
| POST | /v1/operator/frames/{frame_id}/skips | SkipRequest | 200 SkipAccepted |
| POST | /v1/operator/pauses | PauseRequest | 200 PauseView |
| DELETE | /v1/operator/pauses/{pause_id} | — | 200 PauseView (Carry on) |
| POST | /v1/operator/never-show | NeverShowRequest | 200 NeverShowAdded |
| DELETE | /v1/operator/never-show/{entry_id} | — | 204 (Undo, Show again) |
| GET | /v1/operator/never-show | — | 200 NeverShowListView |

Refusals answer `{"error": <WallActionRefusal>, "frame_id": <id, when one>}` with the status its
vocabulary names (central/wall_actions/model.py); a lock that times out is 503 `lock_busy`
(central/lock_waits.py).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final, TypeVar
from uuid import UUID

from fastapi import Depends, FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from central.actor import Actor
from central.operator_auth import OPERATOR_PREFIX
from central.request_body import capped_body
from central.wall_actions.model import (
    NeverShowAdded,
    NeverShowListView,
    NeverShowRequest,
    PauseRequest,
    PauseView,
    SkipAccepted,
    SkipRequest,
    WallActionRefusal,
)
from central.wall_actions.ports import WallActionCommands, WallActionRefused
from contracts.identifiers import Identifier

SKIPS_PATH: Final = OPERATOR_PREFIX + "frames/{frame_id}/skips"
PAUSES_PATH: Final = OPERATOR_PREFIX + "pauses"
PAUSE_PATH: Final = OPERATOR_PREFIX + "pauses/{pause_id}"
NEVER_SHOW_PATH: Final = OPERATOR_PREFIX + "never-show"
NEVER_SHOW_ENTRY_PATH: Final = OPERATOR_PREFIX + "never-show/{entry_id}"

MAX_WALL_ACTION_BYTES: Final = 16_384   # a pause naming every Frame of a large wall fits many times over

REFUSAL_STATUS: Final[dict[WallActionRefusal, int]] = {
    WallActionRefusal.UNKNOWN_FRAME: 404,
    WallActionRefusal.NOTHING_PLANNED: 409,
    WallActionRefusal.RESTING: 409,
    WallActionRefusal.CONTINUING: 409,
    WallActionRefusal.SECURED: 409,
    WallActionRefusal.PAUSED: 409,
    WallActionRefusal.NO_PREVIOUS: 409,
    WallActionRefusal.NOT_PAUSED: 404,
    WallActionRefusal.UNKNOWN_PHOTO: 404,
    WallActionRefusal.NOT_LISTED: 404,
    WallActionRefusal.PAUSE_LENGTH: 422,
    WallActionRefusal.INVALID: 422,
}
"""Each wall action refusal's HTTP status (central/wall_actions/model.py names them): the one home."""

_Body = TypeVar("_Body", bound=BaseModel)


def _refused(code: str, frame_id: str | None = None) -> JSONResponse:
    refusal = WallActionRefusal(code)
    body: dict[str, str] = {"error": refusal.value}
    if frame_id is not None:
        body["frame_id"] = frame_id
    return JSONResponse(body, status_code=REFUSAL_STATUS[refusal])


async def _read(raw: Request, model: type[_Body]) -> _Body:
    """The body as `model`; a pause's length outside its range is `PAUSE_LENGTH`, any other body that
    does not read `INVALID` (each a `WallActionRefused`)."""
    body = await capped_body(raw, MAX_WALL_ACTION_BYTES,
                             lambda: WallActionRefused(WallActionRefusal.INVALID.value))
    try:
        return model.model_validate_json(body)
    except ValidationError as error:
        fields = {tuple(each["loc"])[:1] for each in error.errors()}
        code = WallActionRefusal.PAUSE_LENGTH if fields == {("seconds",)} else WallActionRefusal.INVALID
        raise WallActionRefused(code.value) from None


async def _answer(command: Callable[[], Any]) -> Any:
    try:
        return await run_in_threadpool(command)
    except WallActionRefused as refused:
        return _refused(refused.code, refused.frame_id)


def mount_wall_action_routes(app: FastAPI, *, admin: Any, operate: Any, actions: WallActionCommands) -> None:
    """Declare the routes above on `app` and the handler of `WallActionRefused`."""

    @app.exception_handler(WallActionRefused)
    async def refused(_: Request, refusal: WallActionRefused) -> JSONResponse:
        return _refused(refusal.code, refusal.frame_id)

    @app.post(SKIPS_PATH, response_model=SkipAccepted)
    async def skip(frame_id: Identifier, raw: Request, by: Actor = Depends(operate)):
        """Skip or Previous of the Frame's photo now."""
        request = await _read(raw, SkipRequest)
        return await _answer(lambda: actions.skip(frame_id, request.request_id, request.kind, by=by))

    @app.post(PAUSES_PATH, response_model=PauseView)
    async def pause(raw: Request, by: Actor = Depends(operate)):
        """Pause each Frame on its photo now, all or none."""
        request = await _read(raw, PauseRequest)
        return await _answer(lambda: actions.pause(request.frame_ids, request.request_id, request.seconds, by=by))

    @app.delete(PAUSE_PATH, response_model=PauseView)
    async def carry_on(pause_id: UUID, by: Actor = Depends(operate)):
        """Carry on: the pause ends now."""
        return await _answer(lambda: actions.carry_on(pause_id, by=by))

    @app.post(NEVER_SHOW_PATH, response_model=NeverShowAdded)
    async def never_show(raw: Request, by: Actor = Depends(operate)):
        """Put the photo on the Never show list."""
        request = await _read(raw, NeverShowRequest)
        return await _answer(lambda: actions.never_show(request.asset_id, request.request_id, by=by))

    @app.delete(NEVER_SHOW_ENTRY_PATH, status_code=204, response_class=Response)
    async def show_again(entry_id: UUID, by: Actor = Depends(operate)):
        """Undo and Show again: the entry leaves the list."""
        answer = await _answer(lambda: actions.show_again(entry_id, by=by))
        return answer if isinstance(answer, JSONResponse) else Response(status_code=204)

    @app.get(NEVER_SHOW_PATH, response_model=NeverShowListView, dependencies=[Depends(admin)])
    def never_show_list() -> NeverShowListView:
        return actions.never_show_list()


__all__ = ["NEVER_SHOW_ENTRY_PATH", "NEVER_SHOW_PATH", "PAUSES_PATH", "PAUSE_PATH", "REFUSAL_STATUS", "SKIPS_PATH",
           "mount_wall_action_routes"]
