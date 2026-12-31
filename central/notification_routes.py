"""The operator's Settings › Notifications routes (decision 0050; a composition-root module like
house_routes.py). Every write answers the whole page's view.

| Method | Path | Body | Answer | Refusals |
|---|---|---|---|---|
| GET | /v1/operator/notifications | | NotificationsView | |
| PUT | /v1/operator/notifications/settings | NotificationSettings | NotificationsView | |
| POST | /v1/operator/notifications/channels | ChannelAdd | NotificationsView | 422 address-invalid, not-a-discord-webhook, not-an-ntfy-topic; 409 too-many-channels |
| PUT | /v1/operator/notifications/channels/{id} | ChannelChange | NotificationsView | as above; 404 unknown-channel |
| DELETE | /v1/operator/notifications/channels/{id} | | NotificationsView | 404 unknown-channel |
| POST | /v1/operator/notifications/channels/{id}/test | | ChannelTested | 404 unknown-channel |

Every route takes the operator `admin` dependency. No answer carries a channel's address.
"""
from __future__ import annotations

import asyncio
from typing import Any, Final
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from central.actor import Actor
from central.operator_auth import OPERATOR_PREFIX
from central.problems.model import ChannelRefused, Message, NotificationSettings
from central.problems.ports import MessageSender, Notifications
from central.problems.views import (
    ChannelAdd,
    ChannelChange,
    ChannelTested,
    NotificationsView,
)

NOTIFICATIONS_PATH: Final = OPERATOR_PREFIX + "notifications"
TEST_MESSAGE: Final = Message("test", "Test from Photo Wall", "Messages from Photo Wall arrive here.")


def mount_notification_routes(app: FastAPI, *, admin: Any, notifications: Notifications, sender: MessageSender) -> None:
    """Declare the routes above on `app`; ChannelRefused becomes {"error": code} at its status."""

    @app.exception_handler(ChannelRefused)
    async def refused(request: Request, exc: ChannelRefused) -> JSONResponse:
        return JSONResponse({"error": exc.code}, status_code=exc.status)

    @app.get(NOTIFICATIONS_PATH, dependencies=[Depends(admin)], response_model=NotificationsView)
    def view() -> NotificationsView:
        return notifications.view()

    @app.put(NOTIFICATIONS_PATH + "/settings", response_model=NotificationsView)
    def save(settings: NotificationSettings, by: Actor = Depends(admin)) -> NotificationsView:
        return notifications.save_settings(settings, by=by)

    @app.post(NOTIFICATIONS_PATH + "/channels", response_model=NotificationsView)
    def add(channel: ChannelAdd, by: Actor = Depends(admin)) -> NotificationsView:
        return notifications.add_channel(channel, by=by)

    @app.put(NOTIFICATIONS_PATH + "/channels/{channel_id}", response_model=NotificationsView)
    def change(channel_id: UUID, channel: ChannelChange, by: Actor = Depends(admin)) -> NotificationsView:
        return notifications.change_channel(channel_id, channel, by=by)

    @app.delete(NOTIFICATIONS_PATH + "/channels/{channel_id}", dependencies=[Depends(admin)], response_model=NotificationsView)
    def remove(channel_id: UUID) -> NotificationsView:
        return notifications.remove_channel(channel_id)

    @app.post(NOTIFICATIONS_PATH + "/channels/{channel_id}/test", dependencies=[Depends(admin)], response_model=ChannelTested)
    async def test(channel_id: UUID) -> ChannelTested:
        kind, address = await asyncio.to_thread(notifications.test_target, channel_id)
        sent = await sender.send(kind, address, TEST_MESSAGE)
        at = await asyncio.to_thread(notifications.tested, channel_id, sent)
        return ChannelTested(sent=sent.delivered is True, outcome=sent.outcome, at=at)


__all__ = ["NOTIFICATIONS_PATH", "mount_notification_routes"]
