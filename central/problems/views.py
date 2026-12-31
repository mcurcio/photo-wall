"""What Settings › Notifications reads and sends (decision 0050). Pure. No shape carries an address back."""
from __future__ import annotations

from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from central.problems.model import ChannelKind, ChannelName, NotificationSettings, ProblemLayer
from central.problems.policy import ADDRESS_MAX
from contracts.models import Instant, Model

Address = Annotated[str, StringConstraints(min_length=1, max_length=ADDRESS_MAX)]


class ChannelAdd(Model):
    kind: ChannelKind
    name: ChannelName
    address: Address


class ChannelChange(Model):
    """`address` None keeps the one it has."""
    name: ChannelName
    enabled: bool
    address: Address | None = None


class ChannelView(Model):
    """`host`: all that is shown of its address. `last_tried_at`, `last_outcome`: its newest send, a test
    included ("sent", "status-404", "no-answer"); None: nothing was sent yet."""
    id: UUID
    kind: ChannelKind
    name: str
    host: str
    enabled: bool
    last_tried_at: Instant | None
    last_outcome: str | None


class ProblemView(Model):
    """One problem. `subject` and `part` are its key's, for the link to its page. `told_at` None: nobody
    was told. `clear` : not seen wrong now, and not over yet."""
    id: UUID
    layer: ProblemLayer
    subject: str
    part: str
    title: str
    text: str
    began_at: Instant
    ended_at: Instant | None
    told_at: Instant | None
    clear: bool


class NotificationsView(Model):
    """The page: the choices, the channels in the order they were added, and the problems, the open ones
    first and then the newest that ended."""
    settings: NotificationSettings
    channels: tuple[ChannelView, ...]
    problems: tuple[ProblemView, ...]


class ChannelTested(Model):
    """How a test ended. `outcome` as `ChannelView.last_outcome`."""
    sent: bool
    outcome: str
    at: Annotated[float, Field(ge=0)]


__all__ = ["ChannelAdd", "ChannelChange", "ChannelView", "NotificationsView", "ProblemView", "ChannelTested"]
