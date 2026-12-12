"""Show now's routes (decision 0036, As built: slice 3; a composition-root module like home_routes.py):

| Method | Path | Body | Answer |
|---|---|---|---|
| POST | /v1/operator/activations | ShowNowRequest | Admission |
| POST | /v1/operator/runs/{run_id}/finish | — | RuntimeView (Back to normal: natural completion) |
| POST | /v1/operator/runs/{run_id}/cancel | — | RuntimeView |
| GET | /v1/operator/show-now/ends?frame_id=…&frame_id=… | — | ShowNowEnds (Central's now; the chosen Frames' next Night off) |
| GET | /v1/operator/everyday-defaults | — | EverydayDefaults |
| PUT | /v1/operator/everyday-defaults | EverydayDefaults | EverydayDefaults |

Show now and Back to normal are everyday actions and ask for `operate` (a forced Show now, which
overrides another Run's protected Frames, `configure` too: 403 `forbidden` without it); the ends'
and the defaults' reads ask `admin` (read), the defaults' write `admin` (configure); cancel stays `admin`. Refusals
answer `{"error": <ShowNowRefusal>}` with the status `REFUSAL_STATUS` gives it; the Runtime's other
conflicts keep central/app.py's answer (409).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final, Protocol

from fastapi import Depends, FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from central.actor import Actor
from central.operator_access.model import Permission
from central.request_body import capped_body
from central.runtime import Admission, RuntimeConflict, RuntimeView
from central.runtime_store import RuntimeStore
from central.show_now import (
    EverydayDefaults,
    ShowNowEnds,
    ShowNowRefusal,
    ShowNowRefused,
    ShowNowRequest,
    frame_targets,
    next_night_off,
    resolve_end,
)
from contracts.identifiers import Identifier

ACTIVATIONS_PATH = "/v1/operator/activations"
RUN_CONTROL_PATH = "/v1/operator/runs/{run_id}/{operation}"
EVERYDAY_DEFAULTS_PATH = "/v1/operator/everyday-defaults"
SHOW_NOW_ENDS_PATH = "/v1/operator/show-now/ends"

MAX_SHOW_NOW_BYTES: Final = 16_384   # a request naming every Frame of a large wall fits many times over

REFUSAL_STATUS: Final[dict[ShowNowRefusal, int]] = {
    ShowNowRefusal.UNKNOWN_SCENE: 404,
    ShowNowRefusal.FRAMES_NOT_IN_SCENE: 422,
    ShowNowRefusal.NO_NIGHT_OFF: 409,
    ShowNowRefusal.INVALID: 422,
}
"""Each Show now refusal's HTTP status: the one home of it."""

_RUNTIME_REFUSALS: Final = {refusal.value: refusal for refusal in ShowNowRefusal}


class ShowNowStore(Protocol):
    """Show now's I/O beside the Runtime (central/infra/show_now_store.py `PgShowNow`)."""

    def night_offs(self, frame_ids: tuple[str, ...], now: float) -> dict[str, float | None]:
        """Each Frame's next off instant after `now` by its power timetable (Night off, holds and set
        times, central/power/timetable.py), None when it turns off at no time ahead."""
        ...

    def defaults(self) -> EverydayDefaults:
        """Settings #84 and #86 (a missing document reads `EverydayDefaults()`)."""
        ...

    def save_defaults(self, defaults: EverydayDefaults, *, by: Actor) -> EverydayDefaults:
        """Replace them (last write wins; an equal save writes nothing)."""
        ...


def _refused(code: ShowNowRefusal) -> JSONResponse:
    return JSONResponse({"error": code.value}, status_code=REFUSAL_STATUS[code])


def mount_show_now_routes(app: FastAPI, *, admin: Any, operate: Any, holds: Callable[[Request, Permission], bool],
                          runtime: RuntimeStore, show_now: ShowNowStore) -> None:
    """Declare the routes above on `app`. `holds` (central/operator_auth.py `OperatorAuth.holds`)
    answers whether the admitted principal also holds a permission: Show now asks `operate`, and a
    forced one, which overrides another Run's protected Frames, asks `configure` too."""

    def start(request: ShowNowRequest, by: Actor) -> Admission:
        # "Until Night off" is read before the Runtime's locks (a READ ONLY transaction of its own)
        # and resolved at the admission's own now, so the end never precedes the start.
        offs = (show_now.night_offs(request.frame_ids, runtime.clock.utc())
                if request.end.kind == "night-off" else {})
        return runtime.activate(
            request.scene_id, request.activation_id, by=by,
            frames=frame_targets(request.frame_ids),
            ends_at=lambda now: resolve_end(request.end, now, offs),
            priority=request.priority, repeat=request.repeat, force=request.force,
            expires_at=request.expires_at,
        )

    @app.post(ACTIVATIONS_PATH, response_model=Admission)
    async def activate(raw: Request, by: Actor = Depends(operate)):
        """Show now on the chosen Frames until its end; a repeated `activation_id` is answered with
        the first answer."""
        try:
            body = await capped_body(raw, MAX_SHOW_NOW_BYTES, lambda: ShowNowRefused(ShowNowRefusal.INVALID))
            request = ShowNowRequest.model_validate_json(body)
            if request.force and not holds(raw, "configure"):
                return JSONResponse({"error": "forbidden"}, status_code=403)
            return await run_in_threadpool(start, request, by)
        except ValidationError:
            return _refused(ShowNowRefusal.INVALID)
        except ShowNowRefused as refused:
            return _refused(refused.code)
        except RuntimeConflict as conflict:
            if conflict.code in _RUNTIME_REFUSALS:
                return _refused(_RUNTIME_REFUSALS[conflict.code])
            raise

    @app.post(RUN_CONTROL_PATH.format(run_id="{run_id}", operation="finish"), response_model=RuntimeView)
    def back_to_normal(run_id: Identifier, by: Actor = Depends(operate)):
        """Back to normal: the Run finishes by natural completion, which reveals the schedule's
        current state."""
        return runtime.command_current("finish", run_id, by=by)

    @app.post(RUN_CONTROL_PATH.format(run_id="{run_id}", operation="cancel"), response_model=RuntimeView)
    def cancel(run_id: Identifier, by: Actor = Depends(admin)):
        return runtime.command_current("cancel", run_id, by=by)

    @app.get(SHOW_NOW_ENDS_PATH, response_model=ShowNowEnds, dependencies=[Depends(admin)])
    def ends(frame_id: list[Identifier] = Query(default_factory=list)) -> ShowNowEnds:
        now = runtime.clock.utc()
        return ShowNowEnds(now=now, night_off=next_night_off(show_now.night_offs(tuple(frame_id), now))
                           if frame_id else None)

    @app.get(EVERYDAY_DEFAULTS_PATH, response_model=EverydayDefaults, dependencies=[Depends(admin)])
    def defaults() -> EverydayDefaults:
        return show_now.defaults()

    @app.put(EVERYDAY_DEFAULTS_PATH, response_model=EverydayDefaults)
    def save_defaults(request: EverydayDefaults, by: Actor = Depends(admin)) -> EverydayDefaults:
        return show_now.save_defaults(request, by=by)


__all__ = ["ACTIVATIONS_PATH", "EVERYDAY_DEFAULTS_PATH", "REFUSAL_STATUS", "RUN_CONTROL_PATH", "SHOW_NOW_ENDS_PATH",
           "ShowNowStore", "mount_show_now_routes"]
