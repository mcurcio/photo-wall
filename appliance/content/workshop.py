"""This Pi's own media work (`photo-wall-media.service`, decision 0068): media/work at a socket only Content can open.
systemd starts it at the first request, and it ends once nothing was asked for a minute, so it costs no memory between.
It reads the library with the setup Content keeps, and so runs as Content's user."""
from __future__ import annotations

import asyncio
import logging
import os
import socket
from typing import Final

from appliance.content.files import ContentFiles
from appliance.kernel.given_socket import systemd_listener
from media.immich import ImmichClient, LibraryLimits
from media.work import heif
from media.work.bench import Bench
from media.work.door import Door
from media.work.picture import PIXELS_ON_A_PI

log = logging.getLogger(__name__)

IDLE_SECONDS: Final = 60.0
ORIGINALS: Final = LibraryLimits(max_answer_bytes=2 * 1024**2, max_fetch_bytes=24 * 1024**2)
"""The largest original it takes: a file waits in this program's memory while it is worked on."""


def _library(files: ContentFiles) -> ImmichClient | None:
    setup, _ = files.setup()
    return None if setup is None else ImmichClient.for_connection(setup.library.secret(), limits=ORIGINALS)


def reads_heif_too() -> None:
    """Without the system's libheif it still makes every other photo."""
    try:
        heif.register()
    except OSError:
        log.warning("media work: no libheif here, so a HEIC photo is shown from the library's own copy")


async def run(files: ContentFiles, door_socket: socket.socket) -> None:
    reads_heif_too()
    bench = Bench(lambda: _library(files), reads=reads_heif_too, pixels_max=PIXELS_ON_A_PI)
    await Door(bench).serve(door_socket, idle=IDLE_SECONDS)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)             # it logs addresses
    asyncio.run(run(ContentFiles(), systemd_listener(os.environ, os.getpid())))


if __name__ == "__main__":
    main()
