"""Media work as a service of its own (decision 0069): `python -m media.work.service`. It needs the photo library and
nothing of Central's: no database and no message bus. It keeps the clips it made (decision 0070) in a folder of its own.

| Variable | Holds |
|---|---|
| `PHOTO_WALL_IMMICH_URL`, `PHOTO_WALL_IMMICH_API_KEY` or `_FILE` | The library, as Central takes them (central/photo_library/provisioning.py) |
| `PHOTO_WALL_MEDIA_SERVICE_KEY` or `_FILE` | What a Node must send to be heard: 16 characters or more, Central's own setting of that name |
| `PHOTO_WALL_MEDIA_SERVICE_AT_ONCE` | How many pictures it makes together (2); beside them, one clip |
| `PHOTO_WALL_MEDIA_SERVICE_CLIPS` | The folder of its clips (`photo-wall-clips` in the temporary folder). On a disk that lasts, a restart makes none of them again |
| `PHOTO_WALL_MEDIA_SERVICE_CLIPS_MB` | The most they take there (1024); beside them one video as it was recorded, up to 256 MB, while its clip is made |"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from central.photo_library.media_service import read_key
from central.photo_library.model import ConnectionSecret
from central.photo_library.provisioning import SetByDeployment, read_setting
from media.immich import ImmichClient
from media.limits import PreparationLimits
from media.models import MediaError
from media.prepare import Preparer, VideoRecipe
from media.work.bench import Bench
from media.work.clip_room import ClipRoom, prepared
from media.work.door import Door

log = logging.getLogger(__name__)

PORT: Final = 8095
AT_ONCE_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_AT_ONCE"
CLIPS_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_CLIPS"
CLIPS_MB_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_CLIPS_MB"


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
    at_once = _number(environ, AT_ONCE_VARIABLE, 2, most=64)
    folder = Path(environ.get(CLIPS_VARIABLE, "").strip() or Path(tempfile.gettempdir()) / "photo-wall-clips")
    keeps = _number(environ, CLIPS_MB_VARIABLE, 1024, most=1024**2) * 1024**2
    secret = ConnectionSecret(connection_ref="media-service", base_url=library.url, api_key=library.key, bound_user=None)
    key = read_key(environ, read)
    reads_all()

    def opened() -> ImmichClient:
        return ImmichClient.for_connection(secret)

    clips: ClipRoom | None = None
    try:
        clips = ClipRoom(prepared(opened, Preparer()), VideoRecipe().model_dump_json(), folder, keeps=keeps)
    except MediaError:
        log.warning("media service: no ffmpeg here, so it makes pictures and no clips")
    except OSError as error:
        raise ValueError(f"{CLIPS_VARIABLE} names a folder that cannot be used: {error.strerror}") from None
    return Door(Bench(opened, reads=reads_all, at_once=at_once, pixels_max=PreparationLimits().max_pixels), clips=clips, key=key)


def _number(environ: Mapping[str, str], name: str, usual: int, *, most: int) -> int:
    given = environ.get(name, "").strip() or str(usual)
    if not given.isdigit() or not 1 <= int(given) <= most:
        raise ValueError(f"{name} is not a number from 1 to {most}")
    return int(given)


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
