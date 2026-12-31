"""A change someone is trying on a display, as the Pi remembers it (decision 0060): when Central last spoke of
it, and what each display setting was before the first write. Pure, but for the file store.

It is a lease: it holds while Central's word is younger than rules/kept_pictures.py TRYING_SECONDS, so that it
was given up is read from the clock, never stored. It is kept across restarts of the controller (Weston's
restart ends it, and trying a signal range restarts Weston), so a new controller neither starts the lease again
nor forgets what to put back.

Rules this module owns (one home each):
- **One per display** (`next_tried`): it belongs to the display it was tried on, never to the port: another
  display there has none, and this display takes it along to another port.
- **A word of Central** is a new `trying`, or a picture document with a newer change while it is being tried.
  The same word read again (a new controller reads the bus again, a display comes back) is none.
- **Its end** (`over`): Central says nothing is being tried. When the kept picture is then the one the document
  carries, it was kept, and there is nothing to put back. Otherwise it was put back, and the Pi does so itself
  until it carried out a later document, which names what Central knows of.
- **What to put back** (`put_back`): each setting written since the change began, at the first value read.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Protocol

from contracts.node_kept_pictures import KeptPicture
from contracts.node_output import DisplayIdentity
from contracts.node_picture import PictureDocument, VcpCode
from rules.kept_pictures import TRYING_SECONDS, carries

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Tried:
    """`said`: the last `trying` Central said. `change`: the newest picture change that carried it. `heard`: the
    Pi's monotonic clock at Central's last word (the same clock in every process until the Pi restarts)."""
    display: DisplayIdentity
    said: int
    change: int
    heard: float
    befores: Mapping[VcpCode, int]
    over: bool = False

    def live(self, now: float) -> bool:
        """Whether the change is still being tried at `now`."""
        return not self.over and now - self.heard < TRYING_SECONDS

    def put_back(self, document: PictureDocument) -> dict[VcpCode, int]:
        """The codes `document`'s port puts back; a document later than the change has the last word."""
        return {**self.befores, **(document.hardware if document.picture_change > self.change else {})}

    def read_before(self, code: VcpCode, value: int) -> Tried:
        """`code` read `value` just before a write: the first one is kept."""
        return self if code in self.befores else replace(self, befores={**self.befores, code: value})


def next_tried(tried: Tried | None, kept: KeptPicture, document: PictureDocument | None, *,
               carried_out: bool, now: float) -> Tried | None:
    """What is remembered of `kept`'s display from `now` on (the module's rules). `document`: the latest one of
    `kept`'s port, and `carried_out` whether it is. A clock behind `heard` is another start of the Pi's."""
    if tried is not None and (tried.display != kept.display or tried.heard > now):
        tried = None
    change = 0 if document is None else document.picture_change
    if kept.trying is not None:
        if tried is None or tried.over:
            return Tried(kept.display, kept.trying, change, now, {})
        if kept.trying != tried.said or change > tried.change:
            return replace(tried, said=kept.trying, change=max(change, tried.change), heard=now)
        return tried
    if tried is None:
        return None
    if not tried.over:
        return None if document is not None and carries(document, kept.picture) else replace(tried, over=True)
    return None if change > tried.change and carried_out else tried


class TriedChanges(Protocol):
    """Each port's `Tried`, kept across controller restarts."""

    def last(self, output_id: str) -> Tried | None: ...

    def record(self, output_id: str, tried: Tried | None) -> None: ...


class FileTriedChanges:
    """`TriedChanges` as one small JSON file per port in `directory` (the controller's preserved runtime
    directory: it outlives the controller, not a restart of the Pi). A file that does not read is none; a
    failed write is logged."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def _path(self, output_id: str) -> Path:
        return self._directory / f"tried-{output_id}.json"

    def last(self, output_id: str) -> Tried | None:
        try:
            value = json.loads(self._path(output_id).read_text())
            tried = Tried(**{**value, "display": DisplayIdentity(**value["display"])})
            whole = (tried.said, tried.change, *tried.befores.values())
            if any(type(number) is not int for number in whole) or type(tried.heard) is not float or type(tried.over) is not bool:
                return None
            return tried
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None

    def record(self, output_id: str, tried: Tried | None) -> None:
        path = self._path(output_id)
        partial = path.with_suffix(".partial")
        try:
            if tried is None:
                path.unlink(missing_ok=True)
                return
            partial.write_text(json.dumps({**asdict(tried), "heard": float(tried.heard)}))
            os.replace(partial, path)
        except OSError:
            log.warning("picture: could not record what is being tried on %s", output_id, exc_info=True)


__all__ = ["FileTriedChanges", "Tried", "TriedChanges", "next_tried"]
