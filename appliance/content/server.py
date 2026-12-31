"""The own show's photos over HTTP, to this Pi alone (decision 0063): GET of a photo at the path its queue
names (contracts/models.py `Variant.path`), on the loopback address. The Player checks what it is given."""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import Final

from contracts.own_show import OWN_MEDIA_PORT

REQUEST_SECONDS: Final = 10.0
MAX_HEAD: Final = 8192


async def serve(photo: Callable[[str], bytes | None], *, port: int = OWN_MEDIA_PORT) -> asyncio.Server:
    """Serving; `photo` answers a path's JPEG. OSError when the port is taken."""
    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            async with asyncio.timeout(REQUEST_SECONDS):
                method, _, rest = (await reader.readuntil(b"\r\n\r\n")).partition(b" ")
                path = rest.partition(b" ")[0].decode("ascii", "replace")
                body = photo(path) if method == b"GET" else None
                head = ("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n" if body is None else
                        f"HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\nContent-Length: {len(body)}\r\n")
                writer.write(head.encode() + b"Connection: close\r\n\r\n" + (body or b""))
                await writer.drain()
        writer.close()
    return await asyncio.start_server(answer, "127.0.0.1", port, limit=MAX_HEAD)
