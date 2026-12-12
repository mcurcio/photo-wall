"""When what a Frame's word is composed from changed on a Node's side: what the Node, its Player, its
HDMI ports or their Displays state, what its Player reports of its Frames, or whether Central reaches the
Node. The commit that stored the change notifies (`notify_node_statement_in`), so Central's scheduler
keeps the Frame's status when it arrives, not at the next idle tick (decision 0038; bench finding: the
word was kept late, and each read of Home gave another since). PostgreSQL sends the NOTIFY only when the
transaction commits.

Only the scheduler listens (central/app.py): a Player's session socket waits on its own channel
(central/infra/player_state_wakes.py), so a Node that states something never wakes a Player.

`StatementWakes` is the link store's `RecordJudge` for the keys that count: a Node's measurements, its
facts, its pictures and its light meter wake nobody, and neither does a Frame report that changed only
the light on its wall, which daylight moves all day.
"""
from __future__ import annotations

from typing import Any, Final

from contracts.node_impeded import IMPEDED_KEY
from contracts.node_output import OUTPUT_IDS
from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY
from contracts.node_ports import display_state_key, port_state_key
from contracts.node_state import (
    FRAMES_KEY,
    HOST_LINE,
    HOST_NODE_KEY,
    PLAYER_LINE,
    decode_frame_reports,
)
from nodeapi.buffers import KV_OPERATION_HEADER, state_prefix, state_stream
from nodeapi.epoch import Token
from nodeapi.pull import Read

NODE_STATEMENTS_CHANNEL: Final = "photo_wall_node_statements"     # payload: empty

_DISPLAY_LINE: Final = "display"
_FRAMES: Final = state_prefix(PLAYER_LINE) + FRAMES_KEY
_STATEMENTS: Final[frozenset[str]] = frozenset({
    state_prefix(HOST_LINE) + HOST_NODE_KEY, state_prefix(APPS_LINE) + PLAYER_STATE_KEY,
    state_prefix(PLAYER_LINE) + IMPEDED_KEY, _FRAMES,
    *(state_prefix(_DISPLAY_LINE) + key(output_id) for output_id in OUTPUT_IDS
      for key in (port_state_key, display_state_key))})
# The state buckets that hold them: where the worker wires `StatementWakes` (central/node_bus_wiring.py).
STATEMENT_STREAMS: Final[tuple[str, ...]] = tuple(
    state_stream(line) for line in (HOST_LINE, APPS_LINE, _DISPLAY_LINE, PLAYER_LINE))

_Said = tuple[tuple[object, ...], ...]


def notify_node_statement_in(conn: Any) -> None:
    """Wake the scheduler when the caller's transaction commits: what a Node states of itself, or whether Central reaches it, changed."""
    conn.execute("SELECT pg_notify(%s, '')", (NODE_STATEMENTS_CHANNEL,))


def _said(raw: bytes) -> _Said | None:
    """What a `frames` value says that a Frame's word is composed from; None when it does not decode."""
    try:
        reports = decode_frame_reports(raw)
    except ValueError:
        return None
    return tuple((each.frame_id, each.generation, each.output_id, each.showing, each.continuing_since is not None,
                  None if each.not_drawn is None else each.not_drawn.reason) for each in reports.frames)


class StatementWakes:
    """RecordJudge: one NOTIFY in the commit that stored a statement a Frame's word is composed from."""

    def __init__(self) -> None:
        # Each Node's last `frames` value, only to keep quiet about one that says the same: none kept means
        # wake, and so does the value kept, judged again (its commit was rolled back with its NOTIFY).
        self._frames: dict[str, tuple[Token, _Said]] = {}

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None:
        changed = [item.subject for item in items if item.subject in _STATEMENTS
                   and (item.subject != _FRAMES or self._changed(device_id, item))]
        if changed:
            notify_node_statement_in(conn)

    def _changed(self, device_id: str, item: Read) -> bool:
        """Whether the `frames` value says something else than the last one, which it replaces."""
        before = self._frames.pop(device_id, None)
        said = None if (item.headers or {}).get(KV_OPERATION_HEADER) else _said(item.data)
        if said is None:
            return True
        self._frames[device_id] = (item.token, said)
        return before is None or before[0] == item.token or before[1] != said


__all__ = ["NODE_STATEMENTS_CHANNEL", "STATEMENT_STREAMS", "StatementWakes", "notify_node_statement_in"]
