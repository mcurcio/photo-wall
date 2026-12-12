"""Home's route (decision 0036; a composition-root module like central_errors_routes.py), its shape
central/frame_status/views.py's:

| Method | Path | Answer |
|---|---|---|
| GET | /v1/operator/home | HomeView: the house word, each Wall's Frames with their status, the overrides, now and next |
| GET | /v1/operator/home/changes | `text/event-stream` (decision 0039): an event `home`, with no data, each time a commit says Home's document may have changed |

It takes the operator `admin` dependency (a read), and answers with `ETag: "<change>"`; asked
with `If-None-Match` naming the document's current change, it answers 304 with no body, so an
unchanged wall costs none. A store failure answers 500: never "all good".

The changes stream (decision 0039, the live map) carries no document: Event Notification. Each event
says a commit notified Home's channel (central/infra/home_wakes.py: a Frame's presented layer changed,
or a Frame's word was kept), and the console reads Home at once with `If-None-Match`. It takes the same
`admin` dependency at connect, opens with a `retry:` line, sends nothing else of its own, and ends
when the client goes.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Final, Protocol

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import StreamingResponse

from central.frame_status.views import HomeView
from central.operator_auth import OPERATOR_PREFIX

HOME: Final = OPERATOR_PREFIX + "home"
HOME_CHANGES: Final = HOME + "/changes"
HOME_CHANGE_EVENT: Final = "home"     # the changes stream's one event name
HOME_RETRY_MS: Final = 1000      # the stream's `retry:`: how soon the browser reconnects after a cut
_STREAM_HEADERS: Final = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


class HomeQueries(Protocol):
    """Home's read (central/infra/frame_status_store.py `PgFrameStatus`)."""

    def home(self) -> HomeView: ...


class HomeWakes(Protocol):
    """When a commit may have changed Home's document (central/infra/commit_wakes.py `CommitWakes` on
    central/infra/home_wakes.py `HOME_CHANNEL`): a count that only grows, so a waiter misses none."""

    def count(self) -> int: ...

    async def after(self, seen: int) -> int:
        """The count, once it differs from `seen`."""
        ...


def etag(change: int) -> str:
    """The entity tag of a document at `change` (a strong tag: equal documents, equal numbers)."""
    return f'"{change}"'


def _matches(header: str | None, tag: str) -> bool:
    """Whether an `If-None-Match` header names `tag` (weak comparison, RFC 9110 §13.1.2)."""
    if header is None:
        return False
    named = {each.strip().removeprefix("W/") for each in header.split(",")}
    return "*" in named or tag in named


async def _changes(wakes: HomeWakes) -> AsyncIterator[bytes]:
    """The changes stream's body: its `retry:` line, then one `home` event each time the count moves
    (the wakes that came while an event was being sent are one event). It never ends by itself: Starlette
    cancels it when the client goes."""
    seen = wakes.count()
    yield f"retry: {HOME_RETRY_MS}\n\n".encode()
    while True:
        seen = await wakes.after(seen)
        yield f"event: {HOME_CHANGE_EVENT}\ndata: \n\n".encode()


def mount_home_routes(app: FastAPI, *, admin: Any, home: HomeQueries, wakes: HomeWakes) -> None:
    """Declare both routes. GET HOME_CHANGES (admin at connect): `text/event-stream`, headers
    `Cache-Control: no-store` and `X-Accel-Buffering: no`; first `retry: HOME_RETRY_MS`, then one
    `event: home` with an empty `data:` line each time `wakes.after(seen)` returns (a burst of wakes
    while the client is slow is one event); it reads no database and ends when the client goes."""

    @app.get(HOME_CHANGES, dependencies=[Depends(admin)], response_class=StreamingResponse)
    async def home_changes() -> StreamingResponse:
        return StreamingResponse(_changes(wakes), media_type="text/event-stream", headers=_STREAM_HEADERS)

    @app.get(HOME, dependencies=[Depends(admin)], response_model=HomeView,
             responses={304: {"description": "The document is at the change If-None-Match names."}})
    def read_home(request: Request, response: Response) -> Any:
        view = home.home()
        tag = etag(view.change)
        if _matches(request.headers.get("if-none-match"), tag):
            return Response(status_code=304, headers={"ETag": tag})
        response.headers["ETag"] = tag
        return view


__all__ = ["HOME", "HOME_CHANGES", "HOME_CHANGE_EVENT", "HOME_RETRY_MS", "HomeQueries", "HomeWakes", "etag",
           "mount_home_routes"]
