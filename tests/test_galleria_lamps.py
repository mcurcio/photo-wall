"""Galleria's lamp keeper (custom_components/galleria/lamps.py), over a stand-in for Home Assistant: a
setup's lamps are set through their own domain, put back, and handed back to Adaptive Lighting, except
one a person had taken over before."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

LAMPS = Path(__file__).parents[1] / "custom_components" / "galleria" / "lamps.py"


@pytest.fixture
def lamps(monkeypatch):
    """lamps.py loaded by path: the repository's environment holds no Home Assistant."""
    core, errors, contract = ModuleType("homeassistant.core"), ModuleType("homeassistant.exceptions"), ModuleType("g.contract")
    core.HomeAssistant = object
    errors.HomeAssistantError = RuntimeError
    contract.LampAsks = dict
    package = ModuleType("g")
    package.__path__ = []
    for name, module in {"homeassistant": ModuleType("homeassistant"), "homeassistant.core": core,
                         "homeassistant.exceptions": errors, "g": package, "g.contract": contract}.items():
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location("g.lamps", LAMPS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Home:
    def __init__(self, *, manual=(), adaptive=True, names_lights=True):
        self.calls: list[tuple[str, str, dict]] = []
        switch = SimpleNamespace(attributes={"manual_control": list(manual),
                                             "configuration": {"lights": ["light.a", "light.b"]}})
        if not names_lights:
            del switch.attributes["configuration"]          # "include config in attributes" is off by default
        self.states = SimpleNamespace(async_all=lambda _domain: [switch] if adaptive else [])
        self.services = SimpleNamespace(async_call=self._call, has_service=lambda *_: adaptive)

    async def _call(self, domain, service, data, blocking):
        self.calls.append((domain, service, data))


def _asks(until: float = 100.0) -> dict:
    return {"run": "r", "until": until, "lamps": [
        {"entity_id": "light.a", "on": True, "brightness_percent": 40},
        {"entity_id": "light.b", "on": False, "brightness_percent": None},
        {"entity_id": "switch.c", "on": True, "brightness_percent": 100}]}


def test_each_lamp_is_set_through_its_own_domain_and_only_when_its_ask_changes(lamps):
    home = Home()
    keeper = lamps.LampKeeper(home)
    asyncio.run(keeper.apply(_asks(), 1.0))
    assert [(d, s) for d, s, _ in home.calls] == [
        ("scene", "create"), ("light", "turn_on"), ("light", "turn_off"), ("switch", "turn_on")]
    assert home.calls[1][2] == {"entity_id": "light.a", "brightness_pct": 40}
    assert home.calls[3][2] == {"entity_id": "switch.c"}
    asyncio.run(keeper.apply(_asks(), 2.0))
    assert len(home.calls) == 4


def test_the_lamps_are_handed_back_to_adaptive_lighting_but_one_taken_over_by_a_person(lamps):
    home = Home(manual=["light.b"])
    keeper = lamps.LampKeeper(home)
    asyncio.run(keeper.apply(_asks(), 1.0))
    asyncio.run(keeper.apply(None, 2.0))
    after = [call for call in home.calls[4:]]
    assert [(d, s) for d, s, _ in after] == [
        ("scene", "turn_on"), ("scene", "delete"), ("adaptive_lighting", "set_manual_control")]
    assert after[2][2] == {"lights": ["light.a"], "manual_control": False}
    assert not keeper.active


def test_adaptive_lighting_that_does_not_name_its_lights_gets_every_kept_one_back(lamps):
    home = Home(manual=["light.b"], names_lights=False)
    keeper = lamps.LampKeeper(home)
    asyncio.run(keeper.apply(_asks(), 1.0))
    asyncio.run(keeper.apply(None, 2.0))
    assert [data for _, service, data in home.calls if service == "set_manual_control"] == [
        {"lights": ["light.a"], "manual_control": False}]


def test_a_house_without_adaptive_lighting_only_gets_its_lamps_back(lamps):
    home = Home(adaptive=False)
    keeper = lamps.LampKeeper(home)
    asyncio.run(keeper.apply(_asks(until=5.0), 1.0))
    asyncio.run(keeper.lapse(5.0))
    assert [s for _, s, _ in home.calls[4:]] == ["turn_on", "delete"]
