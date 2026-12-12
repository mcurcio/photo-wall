"""HostCore's unit's stop step (decision 0038), as appliance/apps/last_word.py is the app broker's: once
HostCore has stopped, nobody judges the Node, so what is wrong with it is rewritten as Can't tell. Its
serial, version, boot and start are facts of the boot and stand. Run by `ExecStopPost=` as
`host-core --last-word` (appliance/host/host_runner.py), after a crash too. Only the Node's statement is
rewritten: the Player, the HDMI ports and the Displays have their own writers.
"""
from __future__ import annotations

from typing import Final

from contracts.layers import CANT_TELL
from contracts.node_link import NODE_BUS_URL
from contracts.node_state import HOST_LINE, HOST_NODE_KEY, decode_node_state, encode_node_state
from nodeapi.node import rewrite_state

LAST_WORD_SECONDS: Final = 3.0


def cant_tell(raw: bytes) -> bytes | None:
    """The statement `raw` with `wrong` Can't tell, all else kept; None when `raw` is not a NodeState."""
    try:
        stated = decode_node_state(raw)
    except ValueError:
        return None
    return encode_node_state(stated.model_copy(update={"wrong": CANT_TELL}))


def write_last_word(*, url: str = NODE_BUS_URL) -> bool:
    """Rewrite the line's statement, within LAST_WORD_SECONDS; whether it was written. A HostCore that
    is back and has stated since is left alone."""
    return rewrite_state(HOST_LINE, HOST_NODE_KEY, cant_tell, url=url, timeout=LAST_WORD_SECONDS)


__all__ = ["LAST_WORD_SECONDS", "cant_tell", "write_last_word"]
