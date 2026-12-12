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

from typing import Any, Final

from fastapi import FastAPI

from central.operator_auth import OPERATOR_PREFIX
from central.wall_actions.ports import WallActionCommands

SKIPS_PATH: Final = OPERATOR_PREFIX + "frames/{frame_id}/skips"
PAUSES_PATH: Final = OPERATOR_PREFIX + "pauses"
PAUSE_PATH: Final = OPERATOR_PREFIX + "pauses/{pause_id}"
NEVER_SHOW_PATH: Final = OPERATOR_PREFIX + "never-show"
NEVER_SHOW_ENTRY_PATH: Final = OPERATOR_PREFIX + "never-show/{entry_id}"


def mount_wall_action_routes(app: FastAPI, *, admin: Any, operate: Any, actions: WallActionCommands) -> None:
    """Declare the routes above on `app` and the handler of `WallActionRefused`."""
    ...


__all__ = ["NEVER_SHOW_ENTRY_PATH", "NEVER_SHOW_PATH", "PAUSES_PATH", "PAUSE_PATH", "SKIPS_PATH",
           "mount_wall_action_routes"]
