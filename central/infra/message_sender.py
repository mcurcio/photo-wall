"""Sending one message to one channel over HTTP (decision 0050): Discord, ntfy, or a plain webhook.

A channel's address is its secret, so nothing here logs it or puts it in an outcome: httpx's own request
line, which holds the whole address, is kept out of the log. A redirect is not followed (it would carry the message to a
place nobody named), and of the far end's answer only the status is read."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Final
from urllib.parse import urlsplit, urlunsplit

import httpx

from central.problems.model import ChannelKind, Message, Sent

SEND_SECONDS: Final = 10.0
logging.getLogger("httpx").setLevel(logging.WARNING)


class HttpMessageSender:
    """central.problems.ports `MessageSender`. `transport` is a test's."""

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def send(self, kind: ChannelKind, address: str, message: Message) -> Sent:
        url, body = request_for(kind, address, message)
        try:
            async with asyncio.timeout(SEND_SECONDS), httpx.AsyncClient(timeout=SEND_SECONDS, follow_redirects=False, transport=self._transport) as client, \
                    client.stream("POST", url, json=body) as answer:
                status = answer.status_code
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol):
            return Sent("no-answer", delivered=False)
        except (httpx.HTTPError, httpx.InvalidURL, UnicodeError, TimeoutError):
            return Sent("no-answer", delivered=None)       # it may have been read before the line broke
        return Sent("sent", delivered=True) if 200 <= status < 300 else Sent(f"status-{status}", delivered=False)


def request_for(kind: ChannelKind, address: str, message: Message) -> tuple[str, dict[str, Any]]:
    """PURE. The address to POST to and the JSON to send."""
    if kind == "discord":      # a Frame's name is a person's words: it may mention nobody
        lines = [f"**{message.title}**", message.text, *([message.link] if message.link else [])]
        return address, {"content": "\n".join(lines)[:2000], "allowed_mentions": {"parse": []}}
    if kind == "ntfy":         # published as JSON to the server, so a title may hold any letter
        parts = urlsplit(address)
        base, _, topic = parts.path.rstrip("/").rpartition("/")
        body: dict[str, Any] = {"topic": topic, "title": message.title, "message": message.text,
                                "priority": 4 if message.kind == "began" else 3}
        return urlunsplit((parts.scheme, parts.netloc, base + "/", "", "")), body | ({"click": message.link} if message.link else {})
    return address, {"kind": message.kind, "title": message.title, "text": message.text, "link": message.link}


__all__ = ["SEND_SECONDS", "HttpMessageSender", "request_for"]
