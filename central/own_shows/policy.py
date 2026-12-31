"""Which Nodes Central still has to tell of their own show (decision 0063). Pure."""
from __future__ import annotations

from collections.abc import Mapping

from central.photo_library.own_show import encode_own_setup, setup_digest
from contracts.own_show import ContentStatus

NO_SHOW: bytes = encode_own_setup(None)


def to_send(wanted: Mapping[str, bytes], stated: Mapping[str, ContentStatus]) -> dict[str, bytes]:
    """Device id -> the setup to send it: each Node whose Content states another than the one `wanted` (none:
    no show). A Node whose Content has said nothing is sent nothing, so the library's key never goes to one
    that has no use for it."""
    found = {}
    for device_id, status in stated.items():
        setup = wanted.get(device_id, NO_SHOW)
        if status.setup != setup_digest(setup):
            found[device_id] = setup
    return found


__all__ = ["NO_SHOW", "to_send"]
