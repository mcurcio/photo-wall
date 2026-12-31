"""What the problem routes and the watch depend on (decision 0050)."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from central.actor import Actor
from central.problems.model import ChannelKind, Message, NotificationSettings, Sent
from central.problems.views import ChannelAdd, ChannelChange, NotificationsView


@dataclass(frozen=True, slots=True)
class Due:
    """A message to send now. `address` is the secret: it goes to the sender and nowhere else."""
    id: UUID
    channel_id: UUID
    kind: ChannelKind
    address: str
    message: Message


class MessageSender(Protocol):
    async def send(self, kind: ChannelKind, address: str, message: Message) -> Sent:
        """Send once. Never raises for what the far end does; never logs or answers the address."""
        ...


class Problems(Protocol):
    """The kept problems and their messages, as the watch uses them."""

    def look(self) -> None:
        """Take one look and keep what it changes, its messages queued in the same transaction."""
        ...

    def due(self) -> Sequence[Due]:
        """Claim the oldest message due now on each channel: each is counted as tried before it is sent."""
        ...

    def tried(self, due: Due, sent: Sent) -> None:
        """Keep how a try ended: sent, to be tried again, or given up."""
        ...

    def next_due_in(self) -> float | None:
        """Seconds until the next message is due (0: now); None: none waits."""
        ...


class Notifications(Protocol):
    """Settings › Notifications."""

    def view(self) -> NotificationsView: ...

    def save_settings(self, settings: NotificationSettings, *, by: Actor) -> NotificationsView: ...

    def add_channel(self, add: ChannelAdd, *, by: Actor) -> NotificationsView: ...

    def change_channel(self, channel_id: UUID, change: ChannelChange, *, by: Actor) -> NotificationsView: ...

    def remove_channel(self, channel_id: UUID) -> NotificationsView: ...

    def test_target(self, channel_id: UUID) -> tuple[ChannelKind, str]:
        """The channel's kind and address, for a test's one send."""
        ...

    def tested(self, channel_id: UUID, sent: Sent) -> float:
        """Keep how a test ended on the channel; when."""
        ...


__all__ = ["Due", "MessageSender", "Notifications", "Problems"]
