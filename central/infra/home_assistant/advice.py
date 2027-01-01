"""Which side to update, and what to do about a Home Assistant reference in doubt: one rule each, in
the Home Assistant adapter (DESIGN-r8 §7). Settings' "update Galleria" line derives from
`galleria_advice`; Central's errors read `HomeAssistantAdvice` through
central/central_errors/ports.py `SourceAdvice`.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from central.central_errors.ports import Reference
from central.room_light.model import DoubtReason
from contracts.home_assistant import GALLERIA_CONTRACT, GalleriaBirth

GalleriaAdvice = Literal[
    "update-galleria",   # no birth Central reads, or an older contract than Central's
    "update-central",    # a newer contract than Central's
    "matched",           # the same contract
]


def galleria_advice(birth: GalleriaBirth | None) -> GalleriaAdvice:
    """The contract Galleria was built with against Central's own (GALLERIA_CONTRACT), never the two
    versions: each side has its own. No birth, or one from before contracts were numbered:
    "update-galleria". Pure."""
    if birth is None or birth.contract is None or birth.contract < GALLERIA_CONTRACT:
        return "update-galleria"
    return "update-central" if birth.contract > GALLERIA_CONTRACT else "matched"


class HomeAssistantAdvice:
    """SourceAdvice for SOURCE ("home-assistant") references, over Galleria's last birth."""

    def __init__(self, birth: Callable[[], GalleriaBirth | None]) -> None:
        """`birth` reads Galleria's last birth now (None: none Central reads)."""
        self._birth = birth

    def what_to_do(self, reference: Reference, reason: DoubtReason) -> str:
        """Can't read: which side to update (`galleria_advice`), or a bug when both have the same
        contract; can't tell: check the entity in Home Assistant; link closed: check Home Assistant
        and its Galleria integration."""
        if reason == DoubtReason.CANT_TELL:
            return f"Check {reference.address} in Home Assistant"
        if reason == DoubtReason.LINK_CLOSED:
            return "Check Home Assistant and its Galleria integration"
        return {"update-galleria": "Update Galleria in Home Assistant (HACS) to its newest release",
                "update-central": "Update Photo Wall (Central)",
                "matched": "Photo Wall can't read this Galleria: report a bug"}[
            galleria_advice(self._birth())]

    def called(self, reference: Reference) -> str:
        return reference.address


__all__ = ["GalleriaAdvice", "HomeAssistantAdvice", "galleria_advice"]
