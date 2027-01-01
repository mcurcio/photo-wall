"""The media service the deployment offers the Nodes (decision 0068), from the environment: both of them or neither.

| Variable | Holds |
|---|---|
| `PHOTO_WALL_MEDIA_SERVICE_URL` | Where the Nodes reach it, on the home network |
| `PHOTO_WALL_MEDIA_SERVICE_KEY` or `_FILE` | What they send to be heard; the service's own setting of that name |"""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Final

from pydantic import SecretStr, ValidationError

from central.photo_library.own_show import MediaService

URL_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_URL"
KEY_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_KEY"
KEY_FILE_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_KEY_FILE"

log = logging.getLogger(__name__)


def read_key(environ: Mapping[str, str], read_file: Callable[[str], str]) -> str:
    """ValueError, which never holds the key, when it is unset, set twice, unreadable or too short."""
    key, file = environ.get(KEY_VARIABLE, "").strip(), environ.get(KEY_FILE_VARIABLE, "").strip()
    if bool(key) == bool(file):
        raise ValueError(f"set {KEY_VARIABLE} or {KEY_FILE_VARIABLE}, and one only")
    if file:
        try:
            key = read_file(file).strip()
        except (OSError, UnicodeDecodeError):
            raise ValueError(f"{KEY_FILE_VARIABLE} names a file that cannot be read") from None
    if not (16 <= len(key) <= 256 and key.isascii() and key.isprintable() and " " not in key):
        raise ValueError(f"{KEY_VARIABLE} is not 16 to 256 plain characters")
    return key


def media_service_from(environ: Mapping[str, str], read_file: Callable[[str], str]) -> MediaService | None:
    """None when it is not set; also, with an error in the log, when it is set wrong: the Nodes do their own work."""
    url = environ.get(URL_VARIABLE, "").strip()
    if not url:
        return None
    try:
        return MediaService(url=url, key=SecretStr(read_key(environ, read_file)))
    except ValidationError:
        log.error("media service not offered to the Nodes: %s is not an http address", URL_VARIABLE)
    except ValueError as error:
        log.error("media service not offered to the Nodes: %s", error)
    return None


__all__ = ["KEY_FILE_VARIABLE", "KEY_VARIABLE", "URL_VARIABLE", "media_service_from", "read_key"]
