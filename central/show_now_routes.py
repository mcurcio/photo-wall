"""Show now's routes (decision 0036, As built: slice 3; a composition-root module like home_routes.py):

| Method | Path | Body | Answer |
|---|---|---|---|
| POST | /v1/operator/activations | ShowNowRequest | Admission |
| POST | /v1/operator/runs/{run_id}/finish | — | RuntimeView (Back to normal: natural completion) |
| POST | /v1/operator/runs/{run_id}/cancel | — | RuntimeView |
| GET | /v1/operator/show-now/ends?frame_id=…&frame_id=… | — | ShowNowEnds (Central's now; the chosen Frames' next Night off) |
| GET | /v1/operator/everyday-defaults | — | EverydayDefaults |
| PUT | /v1/operator/everyday-defaults | EverydayDefaults | EverydayDefaults |

Show now and Back to normal are everyday actions and ask for `operate`; the defaults' read asks
`admin` (read), their write `admin` (configure); cancel stays `admin`. Refusals answer
`{"error": <ShowNowRefusal>}`.

Slice S replaces the activation route's body with `ShowNowRequest` and the Runtime's narrowed Run;
until then the two routes below are moved from central/app.py unchanged.
"""
from __future__ import annotations

from typing import Any, Literal, Protocol

from fastapi import Depends, FastAPI
from pydantic import Field

from central.actor import Actor
from central.runtime_store import RuntimeStore
from central.show_now import EverydayDefaults
from contracts.identifiers import Identifier
from contracts.models import Model

ACTIVATIONS_PATH = "/v1/operator/activations"
RUN_CONTROL_PATH = "/v1/operator/runs/{run_id}/{operation}"
EVERYDAY_DEFAULTS_PATH = "/v1/operator/everyday-defaults"
SHOW_NOW_ENDS_PATH = "/v1/operator/show-now/ends"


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


class ActivationRequest(Model):
    """Today's body, moved from central/app.py; slice S replaces it with `central.show_now.ShowNowRequest`."""
    scene_id: Identifier
    activation_id: Identifier
    priority: int = Field(default=0, ge=0)   # above the Default Scene (central.runtime DEFAULT_SCENE_RANK)
    repeat: Literal["ignore", "restart", "queue"] = "ignore"
    force: bool = False
    expires_at: float | None = None


def mount_show_now_routes(app: FastAPI, *, admin: Any, operate: Any, runtime: RuntimeStore,
                          show_now: ShowNowStore) -> None:
    """Declare the routes above on `app`."""

    @app.post(ACTIVATIONS_PATH)
    def activate(request: ActivationRequest, by: Actor = Depends(admin)):
        return runtime.command_current(
            "activate",
            request.scene_id,
            request.activation_id,
            by=by,
            priority=request.priority,
            repeat=request.repeat,
            force=request.force,
            expires_at=request.expires_at,
        )

    @app.post(RUN_CONTROL_PATH)
    def control_run(run_id: Identifier, operation: Literal["finish", "cancel"],
                    by: Actor = Depends(admin)):
        return runtime.command_current(operation, run_id, by=by)


__all__ = ["ACTIVATIONS_PATH", "EVERYDAY_DEFAULTS_PATH", "RUN_CONTROL_PATH", "SHOW_NOW_ENDS_PATH", "ActivationRequest", "ShowNowStore",
           "mount_show_now_routes"]
