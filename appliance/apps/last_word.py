"""The broker unit's stop step (decision 0038): once the broker has stopped, nobody speaks for the
Player, so its last statement is rewritten as Can't tell. Run by `ExecStopPost=` as
`app-broker --last-word` (appliance/apps/broker_runner.py), after a crash too. With the bus down
nothing is written, and a bus started anew holds no statement: both read Can't tell.
"""
from __future__ import annotations

from typing import Final

from contracts.layers import PlayerWord
from contracts.node_link import NODE_BUS_URL
from contracts.node_player import (
    APPS_LINE,
    PLAYER_STATE_KEY,
    decode_player_state,
    encode_player_state,
)
from nodeapi.node import rewrite_state

LAST_WORD_SECONDS: Final = 3.0


def cant_tell(raw: bytes) -> bytes | None:
    """The statement `raw` with its word Can't tell, no notes and no reason or time of a fault, all
    else kept; None when `raw` is not a PlayerState."""
    try:
        stated = decode_player_state(raw)
    except ValueError:
        return None
    return encode_player_state(stated.model_copy(
        update={"state": PlayerWord.CANT_TELL, "notes": (), "why_stopped": None, "wrong_since": None}))


def write_last_word(*, url: str = NODE_BUS_URL) -> bool:
    """Rewrite the line's statement, within LAST_WORD_SECONDS; whether it was written. A broker
    that is back and has stated since is left alone."""
    return rewrite_state(APPS_LINE, PLAYER_STATE_KEY, cant_tell, url=url, timeout=LAST_WORD_SECONDS)


__all__ = ["LAST_WORD_SECONDS", "cant_tell", "write_last_word"]
