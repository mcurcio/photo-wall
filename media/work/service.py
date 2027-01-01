"""Media work as a service of its own (decision 0068): `python -m media.work.service`. It needs the photo library and
nothing of Central's: no database, no message bus, no disk. Several may stand behind one address.

| Variable | Holds |
|---|---|
| `PHOTO_WALL_IMMICH_URL`, `PHOTO_WALL_IMMICH_API_KEY` or `_FILE` | The library, as Central takes them (central/photo_library/provisioning.py) |
| `PHOTO_WALL_MEDIA_SERVICE_KEY` or `_FILE` | What a Node must send to be heard: 16 characters or more, Central's own setting of that name |
| `PHOTO_WALL_MEDIA_SERVICE_AT_ONCE` | How many pieces of work it does together (2) |"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from central.photo_library.media_service import read_key
from central.photo_library.model import ConnectionSecret
from central.photo_library.provisioning import SetByDeployment, read_setting
from media.immich import ImmichClient
from media.limits import PreparationLimits
from media.work.bench import Bench
from media.work.door import Door

PORT: Final = 8095
AT_ONCE_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_AT_ONCE"


def reads_all() -> None:
    """HEIC too, by the binding its image has."""
    import pillow_heif
    pillow_heif.register_heif_opener()


def door_from(environ: Mapping[str, str]) -> Door:
    """ValueError, which names no secret, for a setting that is missing or wrong."""
    def read(path: str) -> str:
        return Path(path).read_text()

    library = read_setting(environ, read)
    if not isinstance(library, SetByDeployment):
        raise ValueError(getattr(library, "reason", "the photo library is not set"))
    at_once = environ.get(AT_ONCE_VARIABLE, "").strip() or "2"
    if not at_once.isdigit() or not 1 <= int(at_once) <= 64:
        raise ValueError(f"{AT_ONCE_VARIABLE} is not a number from 1 to 64")
    secret = ConnectionSecret(connection_ref="media-service", base_url=library.url, api_key=library.key, bound_user=None)
    reads_all()
    return Door(Bench(lambda: ImmichClient.for_connection(secret), reads=reads_all, at_once=int(at_once),
                      pixels_max=PreparationLimits().max_pixels), key=read_key(environ, read))


async def _serve(door: Door, listener: socket.socket) -> None:
    task = asyncio.current_task()
    assert task is not None
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    with contextlib.suppress(asyncio.CancelledError):
        await door.serve(listener)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)             # it logs addresses
    try:
        door = door_from(os.environ)
    except ValueError as error:
        sys.exit(f"media service: {error}")
    asyncio.run(_serve(door, socket.create_server(("", PORT))))


if __name__ == "__main__":
    main()
