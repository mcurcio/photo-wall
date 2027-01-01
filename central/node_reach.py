"""What a Pi keeps itself and Central changes there (decisions 0059 and 0060: Night off and the holds, and its
displays' pictures), as the operator asks of it: which Pis have not taken what is stored now. One answer shape
and one port for every kind of setting."""
from __future__ import annotations

from typing import Literal, Protocol

from contracts.models import Identifier, Model

UnreachedWhy = Literal["offline", "waiting", "cant-tell"]


class UnreachedNode(Model):
    """A Pi that Central has not seen take what is stored now, and the Frames that concerns. `offline`:
    Central does not reach it, so it goes on with what it holds; `waiting`: it is reached and has not taken it
    yet; `cant-tell`: Central cannot say whether it reaches it."""
    device_id: str
    name: str                 # what the Node is called (central/fleet/node_names.py)
    frame_ids: tuple[Identifier, ...]
    why: UnreachedWhy


class NodeReach(Protocol):
    def unreached(self) -> tuple[UnreachedNode, ...]:
        """The Pis that do not hold what is stored for them now, by device id."""
        ...


__all__ = ["NodeReach", "UnreachedNode", "UnreachedWhy"]
