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

from collections.abc import Sequence
from typing import Any, Final

from central.infra.frames_changes import FramesChanges
from contracts.node_impeded import IMPEDED_KEY
from contracts.node_output import OUTPUT_IDS
from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY
from contracts.node_ports import display_state_key, port_state_key
from contracts.node_state import (
    FRAMES_KEY,
    HOST_LINE,
    HOST_NODE_KEY,
    PLAYER_LINE,
    FrameReports,
)
from nodeapi.buffers import state_prefix, state_stream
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



def notify_node_statement_in(conn: Any) -> None:
    """Wake the scheduler when the caller's transaction commits: what a Node states of itself, or whether Central reaches it, changed."""
    conn.execute("SELECT pg_notify(%s, '')", (NODE_STATEMENTS_CHANNEL,))


def _said(reports: FrameReports) -> tuple[tuple[object, ...], ...]:
    """What a `frames` value says that a Frame's word is composed from."""
    return tuple((each.frame_id, each.generation, each.output_id, each.showing, each.continuing_since is not None,
                  None if each.not_drawn is None else each.not_drawn.reason) for each in reports.frames)


class StatementWakes:
    """RecordJudge: one NOTIFY in the commit that stored a statement a Frame's word is composed from."""

    def __init__(self) -> None:
        self._frames = FramesChanges(_said)     # each Node's last `frames` value, as a Frame's word reads it

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None:
        if self.changed(device_id, items):
            notify_node_statement_in(conn)

    def changed(self, device_id: str, items: Sequence[Read]) -> bool:
        """Whether `items` change a statement a Frame's word is composed from: the one rule, which the
        web process's mirror wakes its scheduler by too (decision 0042)."""
        return any([item.subject in _STATEMENTS and (item.subject != _FRAMES or self._frames.changed(device_id, item))
                    for item in items])


__all__ = ["NODE_STATEMENTS_CHANNEL", "STATEMENT_STREAMS", "StatementWakes", "notify_node_statement_in"]
