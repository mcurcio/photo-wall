"""What Content keeps across a restart of itself (decision 0063): the setup as Central sent it, each Frame's
queue, and the photos, in the unit's runtime directory (memory, gone when the Pi is off). The setup holds the
library's key: the directory is this program's alone. Each file is replaced whole, so a stop at any moment
leaves the old or the new one."""
from __future__ import annotations

import logging
import os
from collections.abc import Collection
from pathlib import Path
from typing import Final

from pydantic import ValidationError

from appliance.content.queues import HeldPhoto, Queues
from central.photo_library.own_show import OwnShowSetup, decode_own_setup, setup_digest

log = logging.getLogger(__name__)

CONTENT_DIRECTORY: Final = Path("/run/photo-wall-content")


class ContentFiles:
    def __init__(self, directory: Path = CONTENT_DIRECTORY) -> None:
        self._setup, self._queues, self._photos = directory / "setup", directory / "queues", directory / "photos"
        self._photos.mkdir(mode=0o700, exist_ok=True)

    def setup(self) -> tuple[OwnShowSetup | None, str | None]:
        """The setup held and its digest; (None, None) when there is none, or it is another release's."""
        try:
            raw = self._setup.read_bytes()
            return decode_own_setup(raw), setup_digest(raw)
        except FileNotFoundError:
            return None, None
        except ValueError:
            log.warning("content: the kept setup is not this release's; Central sends its own again")
            return None, None

    def keep_setup(self, raw: bytes) -> None:
        _replace(self._setup, raw)

    def queues(self) -> Queues:
        """The queues held, less any photo whose file is not there."""
        try:
            kept = Queues.model_validate_json(self._queues.read_bytes())
        except (FileNotFoundError, ValidationError):
            return Queues()
        frames = {output: tuple(photo for photo in photos if self._photo(photo.photo.variant.sha256).exists())
                  for output, photos in kept.frames.items()}
        return Queues(frames={output: photos for output, photos in frames.items() if photos})

    def keep_queues(self, queues: Queues) -> None:
        _replace(self._queues, queues.model_dump_json().encode())

    def keep_photo(self, held: HeldPhoto, data: bytes) -> None:
        _replace(self._photo(held.photo.variant.sha256), data)

    def photo(self, sha256: str) -> bytes | None:
        try:
            return self._photo(sha256).read_bytes()
        except FileNotFoundError:
            return None

    def keep_only(self, files: Collection[str]) -> None:
        """Remove every photo but these."""
        for path in self._photos.iterdir():
            if path.name not in files:
                path.unlink(missing_ok=True)

    def _photo(self, sha256: str) -> Path:
        return self._photos / sha256


def _replace(path: Path, data: bytes) -> None:
    new = path.with_name(path.name + ".new")
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
        file.write(data)
    os.replace(new, path)
