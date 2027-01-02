"""The queues' photos and clips over HTTP, to this Pi alone (decision 0063): GET of a file at the path its queue
names (contracts/models.py `Variant.path`), on the loopback address. The Player checks what it is given."""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Final, NamedTuple

from contracts.own_show import OWN_MEDIA_PORT

REQUEST_SECONDS: Final = 10.0             # for its question, and for each part of the answer
MAX_HEAD: Final = 8192


class Served(NamedTuple):
    media_type: str
    size: int
    parts: AsyncGenerator[bytes, None]


async def serve(file: Callable[[str], Awaitable[Served | None]], *, port: int = OWN_MEDIA_PORT) -> asyncio.Server:
    """Serving; `file` answers what is at a path. OSError when the port is taken."""
    async def send(writer: asyncio.StreamWriter, data: bytes) -> None:
        async with asyncio.timeout(REQUEST_SECONDS):
            writer.write(data)
            await writer.drain()

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            async with asyncio.timeout(REQUEST_SECONDS):
                method, _, rest = (await reader.readuntil(b"\r\n\r\n")).partition(b" ")
            found = await file(rest.partition(b" ")[0].decode("ascii", "replace")) if method == b"GET" else None
            if found is None:
                await send(writer, b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            else:
                async with contextlib.aclosing(found.parts) as parts:
                    await send(writer, (f"HTTP/1.1 200 OK\r\nContent-Type: {found.media_type}\r\n"
                                        f"Content-Length: {found.size}\r\nConnection: close\r\n\r\n").encode())
                    async for part in parts:
                        await send(writer, part)
        writer.close()
    return await asyncio.start_server(answer, "127.0.0.1", port, limit=MAX_HEAD)
