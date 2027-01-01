"""Central's state keys as its hub serves them (central/infra/central_state.py PgCentralStateReads), on
real PostgreSQL: what `installation`, `listening`, `room-lights` and `display-switches` contain, from the services the
console's routes call. The keys' transport (the door, a hub restart) is the integration tier's
(tests/integration/test_central_leaf_bridge.py, test_central_worker_hub.py).

Mutation probes: `listening` returning no entity, `room_lights` filtering every light, or the
installation listing no Pi's address -> each test here fails."""
from __future__ import annotations

import psycopg
from test_display_identity import NO_SERIAL, _bind, _frame, _report, enroll_pi
from test_fleet_attempts import SERIAL
from test_node_boot import ALL_READY
from test_node_fleet_hosts import FACTS, Host, _rig, on_line

from central.displays.views import DisplayPowerSettings
from central.infra.central_state import PgCentralStateReads
from central.infra.display_store import PgDisplayCommands, PgDisplayQueries
from central.infra.equipment_wakes import EQUIPMENT_CHANNEL
from central.infra.frame_lighting_store import PgHouseLock
from central.infra.player_versions import PgPlayerVersions
from central.infra.room_light_store import PgRoomLights
from central.room_light.model import (
    ColourSensor,
    ColourSensorRef,
    FixedLight,
    MeasuredLight,
    ReportedLight,
    ReporterRef,
    Sensor,
    SensorRef,
    TypedColour,
)
from contracts.central_api import DisplaySwitch
from contracts.node_host_facts import encode_host_facts_state
from contracts.node_link import node_name
from contracts.node_output import PowerMethod
from contracts.node_state import HOST_FACTS_KEY
from contracts.node_switch import POWER_SWITCH_KEY, PowerSwitches, encode_power_switches


def _reads(registry, *, seeded: bool = False) -> tuple[PgCentralStateReads, PgRoomLights]:
    lights = PgRoomLights(registry.db, PgHouseLock())
    if not seeded:
        _rig(registry)
    versions = PgPlayerVersions(registry.db, registry.clock, ALL_READY, None)
    return PgCentralStateReads(registry.db, registry.clock, versions, lights, lambda: None), lights


def test_the_installation_lists_each_pi_at_the_address_its_host_line_states(registry):
    Host(registry, _rig(registry))
    reads, _ = _reads(registry, seeded=True)
    assert [(each.serial, each.name, each.address) for each in reads.installation().players] == [(SERIAL, node_name(SERIAL), None)]
    on_line(registry, SERIAL, HOST_FACTS_KEY, encode_host_facts_state(FACTS), 1)
    assert [(each.serial, each.address) for each in reads.installation().players] == [(SERIAL, "192.168.1.40")]


def test_listening_names_every_home_assistant_entity_the_setup_names_and_nothing_else(registry):
    reads, lights = _reads(registry)
    assert reads.listening().entities == ()
    lights.save_room_light("spot", ReportedLight(name="Spot", colour=TypedColour(kelvin=4000),
                                                 reporter=ReporterRef(source="home-assistant", address="light.spot")), by="console")
    lights.save_sensor("meter", Sensor(name="Meter", at=SensorRef(source="home-assistant", address="sensor.lux")), by="console")
    lights.save_room_light("window", MeasuredLight(name="Window", colour=TypedColour(kelvin=6500), sensor="meter"), by="console")
    lights.save_colour_sensor("sky", ColourSensor(name="Sky", at=ColourSensorRef(
        source="home-assistant", address="sensor.sun_sky_color_temperature")), by="console")
    assert reads.listening().entities == ("light.spot", "sensor.lux", "sensor.sun_sky_color_temperature")


def test_room_lights_list_each_light_by_name_with_the_entry_the_wall_draws(registry):
    reads, lights = _reads(registry)
    lights.save_room_light("lamp", FixedLight(name="Lamp", colour=TypedColour(kelvin=3000)), by="console")
    document = lights.current()
    listed = reads.room_lights()
    assert listed.change == document.change
    assert {(each.id, each.name) for each in listed.lights} >= {("lamp", "Lamp")}
    assert {each.id: each.entry for each in listed.lights} == dict(document.lights)


def test_display_switches_name_the_switch_of_each_display_an_external_controller_switches(registry):
    """Decision 0065. Saving one wakes whoever waits on the equipment, Central's state among them.

    Mutation probe: list a display whatever its method -> the last line fails."""
    frame, player = _frame(registry, "kitchen"), enroll_pi(registry, SERIAL)
    _bind(registry, frame, player, "HDMI-A-1")
    _report(registry, SERIAL, "HDMI-A-1", NO_SERIAL)
    on_line(registry, SERIAL, POWER_SWITCH_KEY, encode_power_switches(PowerSwitches(ports=())), 1, line="display")
    reads, _ = _reads(registry, seeded=True)
    display_id = PgDisplayQueries(registry.db).frame_power(frame).display_id

    def choose(method: PowerMethod | None, switch: str | None) -> None:
        with psycopg.connect(registry.db.dsn, autocommit=True) as listening:
            listening.execute(f"LISTEN {EQUIPMENT_CHANNEL}")
            PgDisplayCommands(registry.db).set_power_settings(display_id, DisplayPowerSettings(
                power_method=method, switch_input_on_power_on=True, never_off_on_other_input=False,
                power_switch=switch), by="console")
            assert len(list(listening.notifies(timeout=5, stop_after=1))) == 1

    choose(PowerMethod.EXTERNAL, None)
    assert reads.display_switches().switches == ()
    choose(PowerMethod.EXTERNAL, "switch.tv")
    assert reads.display_switches().switches == (DisplaySwitch(serial=SERIAL, output_id="HDMI-A-1", entity_id="switch.tv"),)
    choose(PowerMethod.HDMI_CEC, "switch.tv")
    assert reads.display_switches().switches == ()
