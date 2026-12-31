"""What the own shows need of the world (decision 0063); the adapters are central/infra/own_show_store.py and
central/infra/own_show_sender.py."""
from __future__ import annotations

from typing import Protocol

from central.actor import Actor
from central.own_shows.model import OwnShowChoice, OwnShowView


class OwnShows(Protocol):
    """OwnShowRefused `unknown-node` (404) for a Node that is not enrolled, `unknown-source` (422) for a ref
    that names no saved source's newest revision."""

    def own_show(self, device_id: str) -> OwnShowView: ...

    def keep(self, device_id: str, choice: OwnShowChoice, *, by: Actor) -> OwnShowView:
        """The Node's own show from now on; an equal choice writes nothing."""
        ...

    def stop(self, device_id: str) -> OwnShowView:
        """No show of its own; nothing for a Node that has none."""
        ...


class ContentCalls(Protocol):
    """A method call on one Node (central/infra/node_links.py NodeLinks)."""

    async def call(self, device_id: str, component: str, method: str, payload: bytes, *,
                   timeout: float) -> bytes | None: ...
