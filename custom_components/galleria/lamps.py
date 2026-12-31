"""Room lights a display setup asks for (Central's `lamp-asks`, decisions 0041 §5 and 0048).

Central never drives a light itself: it states what a run asks now, and Galleria sets the lights
through Home Assistant's own services. Before a run first touches a light, Galleria snapshots it
(`scene.create` with `snapshot_entities`, which keeps on/off, brightness and colour); once the asks
are empty, lapse (`until` passed, also while Central cannot be read) or name another run, every
snapshot is put back and deleted. Adaptive Lighting reads that as a person's own choice and would leave
those lights alone from then on, so each light it was driving before is handed back to it
(`adaptive_lighting.set_manual_control` off); one a person had already taken over stays theirs. A light is set again only when its ask changes. Nothing is kept
across a Home Assistant restart: a run interrupted by one leaves its lights where they were stepped.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .contract import LampAsks

_LOGGER = logging.getLogger(__name__)
SCENE_PREFIX = "galleria_lamps_"


def _live(asks: LampAsks | None, now: float) -> bool:
    return bool(asks and asks.get("run") and asks.get("lamps") and asks.get("until", 0) > now)


class LampKeeper:
    """Applies Central's lamp asks and puts every light back afterwards."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._run: str | None = None
        self._until = 0.0
        self._scenes: list[str] = []
        self._kept: set[str] = set()
        self._applied: dict[str, tuple[bool, int | None]] = {}
        self._by_hand: set[str] = set()         # taken over by a person before the run touched them

    @property
    def active(self) -> bool:
        return self._run is not None

    async def apply(self, asks: LampAsks | None, now: float) -> None:
        """Make the lights what `asks` says (or put them back when it asks nothing)."""
        live = _live(asks, now)
        if self._run is not None and (not live or asks is None or asks.get("run") != self._run):
            await self.restore()
        if not live or asks is None:
            return
        self._run = asks.get("run")
        self._until = float(asks.get("until", 0))
        lamps = asks.get("lamps", [])
        new = [lamp["entity_id"] for lamp in lamps if lamp["entity_id"] not in self._kept]
        if new:
            self._by_hand |= set(new) & self._taken_over()
            scene_id = f"{SCENE_PREFIX}{len(self._scenes)}"
            if await self._call("scene", "create", {"scene_id": scene_id, "snapshot_entities": new}):
                self._scenes.append(scene_id)
            self._kept.update(new)
        for lamp in lamps:
            entity_id = lamp["entity_id"]
            want = (lamp["on"], lamp.get("brightness_percent"))
            if self._applied.get(entity_id) == want:
                continue
            if want[0]:
                data: dict[str, Any] = {"entity_id": entity_id}
                if want[1] is not None and entity_id.startswith("light."):
                    data["brightness_pct"] = want[1]
                done = await self._call(entity_id.split(".", 1)[0], "turn_on", data)
            else:
                done = await self._call(entity_id.split(".", 1)[0], "turn_off", {"entity_id": entity_id})
            if done:
                self._applied[entity_id] = want

    async def lapse(self, now: float) -> None:
        """Central could not be read: put the lights back once the last asks lapsed."""
        if self._run is not None and now >= self._until:
            await self.restore()

    async def restore(self) -> None:
        """Every snapshot back, then deleted; the keeper forgets the run."""
        for scene_id in self._scenes:
            await self._call("scene", "turn_on", {"entity_id": f"scene.{scene_id}"})
            await self._call("scene", "delete", {"entity_id": f"scene.{scene_id}"})
        if self._hass.services.has_service("adaptive_lighting", "set_manual_control"):
            for entity_id in sorted(self._followed() - self._by_hand):
                await self._call("adaptive_lighting", "set_manual_control",
                                 {"lights": [entity_id], "manual_control": False})
        self._run, self._until = None, 0.0
        self._scenes, self._kept, self._applied, self._by_hand = [], set(), {}, set()

    def _followed(self) -> set[str]:
        """The kept lights Adaptive Lighting may drive. Its switches name them only where "include config in
        attributes" is on (it is off by default): else every kept light, and it refuses one it does not know."""
        switches = [state.attributes for state in self._hass.states.async_all("switch") if "manual_control" in state.attributes]
        if not all("configuration" in switch for switch in switches):
            return {light for light in self._kept if light.startswith("light.")}
        return self._kept & {light for switch in switches for light in switch["configuration"].get("lights", ())}

    def _taken_over(self) -> set[str]:
        """The lights Adaptive Lighting leaves alone now, because a person set them."""
        return {light for state in self._hass.states.async_all("switch")
                for light in state.attributes.get("manual_control") or ()}

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> bool:
        try:
            await self._hass.services.async_call(domain, service, data, blocking=True)
        except (HomeAssistantError, ValueError) as error:
            _LOGGER.warning("%s.%s for a display setup run: %s", domain, service, error)
            return False
        return True
