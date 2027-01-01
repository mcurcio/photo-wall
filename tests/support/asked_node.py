"""A Node as Central asks it (central/node_queues/ports.py NodeCalls): the real Content behind the bytes that cross
the bus, with no bus."""
from __future__ import annotations

from node.content.test_content import Pi

from appliance.content.runner import answers_of
from central.photo_library.own_show import encode_own_setup
from support.home_immich import HomeImmich, photos, setup
from support.photo_pools import FIXTURE_CONNECTION


def given(frame_id: str = "portrait", library: str = FIXTURE_CONNECTION, **changes) -> bytes:
    """What the Node is set up with: one Frame, and the library the console's sources are of."""
    made = setup(**changes)
    placed = made.frames[0].model_copy(update={"binding": made.frames[0].binding.model_copy(update={"frame_id": frame_id})})
    return encode_own_setup(made.model_copy(update={
        "frames": (placed,), "query": made.query.model_copy(update={"connection_ref": library}),
        "library": made.library.model_copy(update={"connection_ref": library})}))


class AskedNode:
    """NodeCalls: one Node, answering as its Content does."""

    def __init__(self, tmp_path, frame_id: str = "portrait", library: str = FIXTURE_CONNECTION) -> None:
        self.pi = Pi(tmp_path, HomeImmich(photos(*range(1, 10))))
        self.pi.content.take(given(frame_id, library))
        self.away, self.deaf, self.asked = False, False, []

    async def call(self, device_id, component, method, payload, *, timeout):
        self.asked.append((device_id, component, method, payload))
        if self.away:
            return None
        answer = answers_of(self.pi.content)[method](payload)
        return None if self.deaf else answer             # deaf: it is done, and the answer is lost
