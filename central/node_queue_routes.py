"""The operator's routes for the queue a Node plays on a Frame (decision 0067; a composition-root module like
own_show_routes.py). Each asks the Node while the console waits, and nothing of the answer is kept.

| Method | Path | Body | Answer |
|---|---|---|---|
| GET | /v1/operator/frames/{frame_id}/queue | | FrameQueues |
| POST | …/queue/edits | QueueEdit | FrameQueueRead |
| POST | …/queue/skip | QueuePress | 204 |
| POST | …/queue/show-now | ShowSource | 204 |
| POST | …/queue/back-to-normal | QueuePress | 204 |

The read asks `admin`, the rest `operate` (everyday actions). A refusal answers {"error": <QueueRefusal>} with the
status REFUSAL_STATUS gives it, and `change`, which of an edit's changes it was refused for."""
from __future__ import annotations

from typing import Any, Final

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from central.actor import Actor
from central.node_queues.model import (
    FrameQueueRead,
    FrameQueues,
    QueueEdit,
    QueuePress,
    QueueRefusal,
    QueueRefused,
    ShowSource,
)
from central.node_queues.service import FrameQueueService
from contracts.identifiers import Identifier

FRAME_QUEUE_PATH: Final = "/v1/operator/frames/{frame_id}/queue"
REFUSAL_STATUS: Final[dict[QueueRefusal, int]] = {
    QueueRefusal.UNKNOWN_FRAME: 404, QueueRefusal.UNKNOWN_SOURCE: 422, QueueRefusal.UNKNOWN_PHOTO: 422,
    QueueRefusal.OTHER_LIBRARY: 422, QueueRefusal.INVALID: 422, QueueRefusal.NOT_REACHED: 503}
"""Every other refusal is 409: the queue is not as the request takes it to be."""


def mount_node_queue_routes(app: FastAPI, *, admin: Any, operate: Any, queues: FrameQueueService) -> None:
    @app.exception_handler(QueueRefused)
    async def refused(_: Request, exc: QueueRefused) -> JSONResponse:
        return JSONResponse({"error": exc.code.value, **({} if exc.change is None else {"change": exc.change})},
                            status_code=REFUSAL_STATUS.get(exc.code, 409))

    @app.get(FRAME_QUEUE_PATH, dependencies=[Depends(admin)], response_model=FrameQueues)
    async def read(frame_id: Identifier) -> FrameQueues:
        return await queues.read(frame_id)

    @app.post(FRAME_QUEUE_PATH + "/edits", response_model=FrameQueueRead)
    async def edit(frame_id: Identifier, asked: QueueEdit, by: Actor = Depends(operate)) -> FrameQueueRead:
        return await queues.edit(frame_id, asked, by=by)

    @app.post(FRAME_QUEUE_PATH + "/skip", status_code=204, response_model=None)
    async def skip(frame_id: Identifier, asked: QueuePress, by: Actor = Depends(operate)) -> None:
        await queues.skip(frame_id, asked.request, by=by)

    @app.post(FRAME_QUEUE_PATH + "/show-now", status_code=204, response_model=None)
    async def show(frame_id: Identifier, asked: ShowSource, by: Actor = Depends(operate)) -> None:
        await queues.show(frame_id, asked, by=by)

    @app.post(FRAME_QUEUE_PATH + "/back-to-normal", status_code=204, response_model=None)
    async def back_to_normal(frame_id: Identifier, asked: QueuePress, by: Actor = Depends(operate)) -> None:
        await queues.back_to_normal(frame_id, asked.request, by=by)


__all__ = ["FRAME_QUEUE_PATH", "REFUSAL_STATUS", "mount_node_queue_routes"]
