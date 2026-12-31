"""The vocabulary of problems (decision 0050). Pure.

A **problem** is one thing that needs a person. It is known by its `ProblemKey`, the same at every look,
so what is seen now can be matched with what is kept. A **look** is everything Central can say at one
moment: each thing wrong now (`Finding`), and for any other key one `Verdict`. "Not wrong" is three
different answers, and only `CLEAR` may end a problem somebody was told of.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from contracts.models import Model

NOTIFICATION_NAME_MAX: Final = 60
TELL_AFTER_MINUTES_MIN: Final = 1
TELL_AFTER_MINUTES_MAX: Final = 24 * 60


class ProblemLayer(StrEnum):
    """Whose word a problem is."""
    NODE = "node"
    PLAYER = "player"
    PORT = "port"
    DISPLAY = "display"
    CENTRAL = "central"
    FRAME = "frame"


@dataclass(frozen=True, slots=True, order=True)
class ProblemKey:
    """What a problem is about. `subject`: the Node's device id, the Frame's id, or "central"; `part`: the
    HDMI port or Central's job when the layer has several (else ""); `code`: the layer's own word."""
    layer: ProblemLayer
    subject: str
    part: str
    code: str


class Verdict(StrEnum):
    """What a look says of a key it did not find wrong."""
    CLEAR = "clear"            # known, and not wrong
    NOT_KNOWN = "not-known"    # nobody can say now: not heard, off on purpose, or on its way
    GONE = "gone"              # there is no such thing any more: retired, removed, no longer placed


@dataclass(frozen=True, slots=True)
class Finding:
    """Something wrong now, in words. `explained`: another problem found in the same look already says why,
    so this one is timed but not told."""
    key: ProblemKey
    title: str
    text: str
    explained: bool = False


@dataclass(frozen=True, slots=True)
class Look:
    """One look: what is wrong, by key, and the verdict on every other key."""
    wrong: Mapping[ProblemKey, Finding]
    otherwise: Callable[[ProblemKey], Verdict]


@dataclass(frozen=True, slots=True)
class Held:
    """An open problem as kept. `away_since`: since when it has not been seen wrong (None: the last look
    saw it, or could not say); `told_at`: when a message about it was first queued."""
    id: UUID
    key: ProblemKey
    began_at: float
    away_since: float | None
    told_at: float | None


class NotificationSettings(Model):
    """The house's choices (Settings › Notifications, #132 and #134)."""
    tell_after_minutes: int = Field(ge=TELL_AFTER_MINUTES_MIN, le=TELL_AFTER_MINUTES_MAX)
    quiet_during_night_off: bool
    tell_when_over: bool


DEFAULT_SETTINGS: Final = NotificationSettings(tell_after_minutes=15, quiet_during_night_off=True, tell_when_over=True)


ChannelKind = Literal["discord", "ntfy", "webhook"]
ChannelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NOTIFICATION_NAME_MAX)]
MessageKind = Literal["began", "over", "test"]


@dataclass(frozen=True, slots=True)
class Message:
    """What one channel is sent. `link`: the console's page about it (None: Central knows no address)."""
    kind: MessageKind
    title: str
    text: str
    link: str | None = None


@dataclass(frozen=True, slots=True)
class Sent:
    """How a send ended. `outcome` is safe to store and show: "sent", "status-<code>", or a fixed word;
    never the address nor what the far end answered. `delivered`: True or False when known, None when it
    may have arrived."""
    outcome: str
    delivered: bool | None


class ChannelRefusal(StrEnum):
    """Why a channel is not kept."""
    ADDRESS_INVALID = "address-invalid"
    NOT_A_DISCORD_WEBHOOK = "not-a-discord-webhook"
    NOT_AN_NTFY_TOPIC = "not-an-ntfy-topic"
    UNKNOWN_CHANNEL = "unknown-channel"
    TOO_MANY_CHANNELS = "too-many-channels"


class ChannelRefused(Exception):
    """A refusal the routes answer as {"error": code} at `status`."""

    def __init__(self, code: ChannelRefusal, status: int) -> None:
        super().__init__(code.value)
        self.code, self.status = code, status


__all__ = ["DEFAULT_SETTINGS", "NOTIFICATION_NAME_MAX", "TELL_AFTER_MINUTES_MAX", "TELL_AFTER_MINUTES_MIN", "ChannelKind", "ChannelName",
           "ChannelRefusal", "ChannelRefused", "Finding", "Held", "ProblemLayer", "Look", "Message", "MessageKind",
           "NotificationSettings", "ProblemKey", "Sent", "Verdict"]
