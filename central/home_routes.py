"""Home's route (decision 0036; a composition-root module like central_errors_routes.py), its shape
central/frame_status/views.py's:

| Method | Path | Answer |
|---|---|---|
| GET | /v1/operator/home | HomeView: the house word, each Wall's Frames with their status, the overrides, now and next |

It takes the operator `admin` dependency (a read), and answers with `ETag: "<change>"`; asked
with `If-None-Match` naming the document's current change, it answers 304 with no body, so an
unchanged wall costs none. A store failure answers 500: never "all good".
"""
from __future__ import annotations

from typing import Any, Final, Protocol

from fastapi import Depends, FastAPI, Request, Response

from central.frame_status.views import HomeView
from central.operator_auth import OPERATOR_PREFIX

HOME: Final = OPERATOR_PREFIX + "home"


class HomeQueries(Protocol):
    """Home's read (central/infra/frame_status_store.py `PgFrameStatus`)."""

    def home(self) -> HomeView: ...


def etag(change: int) -> str:
    """The entity tag of a document at `change` (a strong tag: equal documents, equal numbers)."""
    return f'"{change}"'


def _matches(header: str | None, tag: str) -> bool:
    """Whether an `If-None-Match` header names `tag` (weak comparison, RFC 9110 §13.1.2)."""
    if header is None:
        return False
    named = {each.strip().removeprefix("W/") for each in header.split(",")}
    return "*" in named or tag in named


def mount_home_routes(app: FastAPI, *, admin: Any, home: HomeQueries) -> None:
    """Declare the route above on `app`."""

    @app.get(HOME, dependencies=[Depends(admin)], response_model=HomeView,
             responses={304: {"description": "The document is at the change If-None-Match names."}})
    def read_home(request: Request, response: Response) -> Any:
        view = home.home()
        tag = etag(view.change)
        if _matches(request.headers.get("if-none-match"), tag):
            return Response(status_code=304, headers={"ETag": tag})
        response.headers["ETag"] = tag
        return view


__all__ = ["HOME", "HomeQueries", "etag", "mount_home_routes"]
