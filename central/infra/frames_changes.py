"""Whether a Node's newest `frames` value (the Player line's Frame reports, contracts/node_state.py) says
something else than the last one, through one projection: the memory both judges of that key share, the
scheduler's wake (central/infra/node_statement_wakes.py `StatementWakes`, what a Frame's word is composed
from) and Home's (central/infra/home_wakes.py `PresentingWakes`, the layer each Frame presents). Each keeps
its own, by its own projection, so daylight moving the light on a wall, which rewrites the value all day,
wakes neither.
"""
from __future__ import annotations

from collections.abc import Callable, Hashable

from contracts.node_state import FrameReports, decode_frame_reports
from nodeapi.buffers import KV_OPERATION_HEADER
from nodeapi.epoch import Token
from nodeapi.pull import Read


class FramesChanges:
    """What each Node's newest `frames` value says through one projection, kept only to stay quiet
    about a value that says the same: none kept means changed, and so does the kept value judged
    again under its own token (its commit was rolled back with its NOTIFY). A removed key or a value
    that does not decode is a change. Not thread-safe: one per judge, as the link store calls it."""

    def __init__(self, said: Callable[[FrameReports], Hashable]) -> None:
        self._said = said
        self._kept: dict[str, tuple[Token, Hashable]] = {}

    def changed(self, device_id: str, item: Read) -> bool:
        """Whether `item` (a `frames` Read of `device_id`) says something else than the last one."""
        before = self._kept.pop(device_id, None)
        if (item.headers or {}).get(KV_OPERATION_HEADER):
            return True
        try:
            said = self._said(decode_frame_reports(item.data))
        except ValueError:
            return True
        self._kept[device_id] = (item.token, said)
        return before is None or before[0] == item.token or before[1] != said


__all__ = ["FramesChanges"]
