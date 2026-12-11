"""Central's errors' route (a composition-root module like power_routes.py), its shape
central/central_errors/views.py's:

| Method | Path | Answer |
|---|---|---|
| GET | /v1/operator/central-errors | CentralErrorsView: the room lights in doubt (Home, House › Lights) |

It takes the operator `admin` dependency. A store failure answers 500: never "nothing in doubt".
"""
from __future__ import annotations

from typing import Any, Final

from fastapi import Depends, FastAPI

from central.central_errors.ports import CentralErrors
from central.central_errors.views import CentralErrorsView
from central.operator_auth import OPERATOR_PREFIX

CENTRAL_ERRORS: Final = OPERATOR_PREFIX + "central-errors"


def mount_central_error_routes(app: FastAPI, *, admin: Any, errors: CentralErrors) -> None:
    """Declare the route above on `app`."""

    @app.get(CENTRAL_ERRORS, dependencies=[Depends(admin)], response_model=CentralErrorsView)
    def central_errors() -> CentralErrorsView:
        return errors.in_doubt()


__all__ = ["CENTRAL_ERRORS", "mount_central_error_routes"]
