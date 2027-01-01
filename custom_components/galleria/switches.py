"""The displays Home Assistant switches for Photo Wall (decision 0065). A Node decides when its display is on or
off and states what it asks (contract.py `PowerSwitches`); this carries an ask out with that display's own Home
Assistant switch, which Central names (`display-switches`), and says what the switch then did.

- **One ask, one service call.** It is sent whatever the switch reads, because its reading may be old, and never
  again: the Node asks anew when it next wants something. A switch that is unavailable is waited for, then sent the
  newest ask, as is one a person has yet to choose in Photo Wall.
- **Followed** is the switch's own reading, at a later look: as asked, or not within FOLLOW_SECONDS or refused.
- **Said until the Node has it:** each look compares what is to be said with what the Node last heard, so nothing
  answered is repeated, after a restart of Home Assistant either. One interrupted by a restart is sent once more.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .contract import AnsweredAsk, PowerSwitches, SwitchedPort, SwitchSaid

_LOGGER = logging.getLogger(__name__)
FOLLOW_SECONDS: Final = 30.0     # how long a switch has to read as asked
CALL_SECONDS: Final = 10.0       # how long one service call may hold a look; the switch's reading decides after it


@dataclass
class _Sent:
    ask: str
    entity_id: str
    at: float
    refused: bool = False


class DisplaySwitches:
    """One Node's displays that Home Assistant switches."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._sent: dict[str, _Sent] = {}        # by HDMI port: the ask being carried out

    async def look(self, asked: PowerSwitches, entities: Mapping[str, str], now: float) -> list[SwitchSaid]:
        """Carry out what `asked` asks of the switches `entities` names by HDMI port, at the monotonic second
        `now`; what the Node has not heard yet."""
        said = [(port, await self._port(port, entities.get(port["output_id"]), now)) for port in asked["ports"]]
        return [word for port, word in said if word != port["said"]]

    async def _port(self, port: SwitchedPort, entity_id: str | None, now: float) -> SwitchSaid:
        output_id, ask, before = port["output_id"], port["ask"], port["said"]
        answered = None if before is None else before["answered"]
        state = None if entity_id is None else self._hass.states.get(entity_id)
        word: SwitchSaid = {"output_id": output_id, "reads": None, "answered": answered, "waiting": None}
        if state is not None and state.state in (STATE_ON, STATE_OFF):
            word["reads"] = "on" if state.state == STATE_ON else "off"
        if answered is not None and answered["ask"] == ask["id"]:
            self._sent.pop(output_id, None)
            return word
        if entity_id is None:
            word["waiting"] = "no-switch-chosen"
            return word
        sent = self._sent.get(output_id)
        if sent is None or (sent.ask, sent.entity_id) != (ask["id"], entity_id):
            if word["reads"] is None:
                word["waiting"] = "switch-offline"
                return word
            sent = self._sent[output_id] = _Sent(ask["id"], entity_id, now)
            sent.refused = not await self._switch(entity_id, on=ask["wanted"] == "on")
            if not sent.refused:
                return word                      # what it reads now may be from before: the next look tells
        if sent.refused or now - sent.at >= FOLLOW_SECONDS:
            followed = not sent.refused and word["reads"] == ask["wanted"]
        elif word["reads"] == ask["wanted"]:
            followed = True
        else:
            return word
        word["answered"] = AnsweredAsk(ask=ask["id"], followed=followed)
        return word

    async def _switch(self, entity_id: str, *, on: bool) -> bool:
        """Whether Home Assistant took the call (False: it refused, and the switch was told nothing)."""
        try:
            async with asyncio.timeout(CALL_SECONDS):
                await self._hass.services.async_call("switch", SERVICE_TURN_ON if on else SERVICE_TURN_OFF,
                                                     {ATTR_ENTITY_ID: entity_id}, blocking=True)
        except TimeoutError:
            _LOGGER.warning("%s is slow to turn %s; what it reads next decides", entity_id, "on" if on else "off")
        except (HomeAssistantError, ValueError) as error:
            _LOGGER.warning("%s was not turned %s for Photo Wall: %s", entity_id, "on" if on else "off", error)
            return False
        return True
