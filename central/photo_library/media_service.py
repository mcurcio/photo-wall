"""The media service the deployment offers the Nodes (decision 0068), from the environment: both of them or neither.

| Variable | Holds |
|---|---|
| `PHOTO_WALL_MEDIA_SERVICE_URL` | Where the Nodes reach it, on the home network |
| `PHOTO_WALL_MEDIA_SERVICE_KEY` or `_FILE` | What they send to be heard; the service's own setting of that name |"""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Final
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_serializer, field_validator

from contracts.models import Model

URL_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_URL"
KEY_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_KEY"
KEY_FILE_VARIABLE: Final = "PHOTO_WALL_MEDIA_SERVICE_KEY_FILE"

log = logging.getLogger(__name__)


class MediaService(Model):
    """A media service (decision 0068) the Node may hand its media work to; what it says no to, the Node does itself."""
    url: str = Field(pattern=r"^https?://[!-~]+$", max_length=2048)
    key: SecretStr = Field(repr=False, min_length=16, max_length=256)

    @field_validator("url")
    @classmethod
    def _can_be_asked(cls, value: str) -> str:
        try:
            address = urlsplit(value)
            can = bool(address.hostname) and address.port != 0         # a port that is no number is a ValueError
        except ValueError:
            can = False
        if not can:
            raise ValueError("media_service_address")
        return value

    @field_serializer("key", when_used="json")
    def _key(self, value: SecretStr) -> str:
        return value.get_secret_value()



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


__all__ = ["MediaService", "KEY_FILE_VARIABLE", "KEY_VARIABLE", "URL_VARIABLE", "media_service_from", "read_key"]
