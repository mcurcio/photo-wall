"""What a Frame's queue needs of the world (decision 0067); the adapters are central/fleet/node_watches.py and
central/infra/node_queue_store.py."""
from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Protocol

from central.actor import Actor
from central.node_queues.model import QueuePhoto
from central.photo_library.model import SourceQuery


class NodeCalls(Protocol):
    async def call(self, device_id: str, component: str, method: str, payload: bytes, *, timeout: float) -> bytes | None:
        """What the Node answered; None when it was not reached or did not answer in time."""
        ...


@dataclass(frozen=True)
class QueueFrame:
    """`library`: the connection its Node's Photo source is of; None: the Node has none, and so no queue."""
    device_id: str | None
    library: str | None


class QueueFacts(Protocol):
    def frame(self, frame_id: str) -> QueueFrame | None: ...

    def library_ids(self, library: str, asset_ids: Collection[str]) -> Mapping[str, str]:
        """The library's id of each that is a photo (no video) of a Photo source of that library."""
        ...

    def photos(self, library: str, library_ids: Collection[str]) -> Mapping[str, QueuePhoto]:
        """Each that is in a Photo source, by the library's id."""
        ...

    def source(self, source_ref: str) -> SourceQuery | None:
        """The query of a saved Photo source's newest revision."""
        ...

    def names(self, actors: Collection[Actor]) -> Mapping[Actor, str]: ...


__all__ = ["NodeCalls", "QueueFacts", "QueueFrame"]
