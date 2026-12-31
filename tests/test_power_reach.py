"""Which Pis do not hold the power policy as it is stored now (decision 0059): GET
/v1/operator/power/unreached, from what each Pi states and whether Central reaches it."""
from __future__ import annotations

import uuid

from support.node_statements import on_the_hub, read_by_central, says
from test_display_identity import AUTH
from test_power_requests import (  # noqa: F401 (a fixture)
    HALL,
    LIVING,
    SERIAL,
    THREE_PM,
    house,
    local,
)

from central.content_catalog.catalog import device_id_for_serial
from central.infra.display_store import DOCUMENT_STREAM
from contracts.node_link import Pipe
from contracts.node_power import POWER_SETUP_KEY, decode_power_setup, encode_held_setup

UNREACHED = "/v1/operator/power/unreached"


def unreached(house) -> list[tuple[str, list[str], str]]:  # noqa: F811
    response = house.client.get(UNREACHED, headers=AUTH)
    assert response.status_code == 200, response.text
    return [(each["device_id"], each["frame_ids"], each["why"]) for each in response.json()]


def missing(why: str) -> list[tuple[str, list[str], str]]:
    return [(device_id_for_serial(SERIAL), [HALL, LIVING], why)]


def takes_its_setup(house) -> bytes:  # noqa: F811
    """The Pi states the setup Central sends it now."""
    raw = house.documents()[POWER_SETUP_KEY]
    says(house.registry, SERIAL, "display", POWER_SETUP_KEY, raw)
    return raw


def test_a_pi_is_listed_until_it_holds_what_is_stored(house):  # noqa: F811
    """Mutation probe: compare nothing (`same_setup` always true) -> the offline Pi is not listed."""
    on_the_hub(house.registry, SERIAL)
    read_by_central(house.registry, SERIAL)
    assert unreached(house) == []                      # states none: an older release, which follows Central's times
    setup = decode_power_setup(takes_its_setup(house))
    assert setup.night_off.frames.frame_ids == (LIVING,)
    assert unreached(house) == []

    assert house.save(2, off="22:00").status_code == 200
    assert unreached(house) == missing("waiting")
    takes_its_setup(house)
    assert unreached(house) == []

    assert house.save(3, off="21:00").status_code == 200
    says(house.registry, SERIAL, "display", POWER_SETUP_KEY, encode_held_setup(None))
    assert unreached(house) == []                      # it could not read it, and follows Central's times


def test_a_pi_that_is_off_is_listed_only_when_it_missed_something(house):  # noqa: F811
    on_the_hub(house.registry, SERIAL)
    read_by_central(house.registry, SERIAL)
    takes_its_setup(house)
    on_the_hub(house.registry, SERIAL, linked=False, at=950.0)
    assert unreached(house) == []                      # it has all there is

    house.hold("off", uuid.uuid4())                    # to 23:00 for the living room, to 07:00 for the hall
    assert unreached(house) == missing("offline")
    house.clock.now = local("2026-10-13T07:00")        # both holds have ended: it missed nothing after all
    assert unreached(house) == []


def test_a_pi_off_since_central_started_is_listed(house):  # noqa: F811
    on_the_hub(house.registry, SERIAL, linked=False)
    assert unreached(house) == missing("offline")


def test_nothing_is_said_without_a_hub(house):  # noqa: F811
    assert house.clock.now == THREE_PM
    assert unreached(house) == []


def test_the_setup_is_sent_first_and_never_on_the_show_pipe(house):  # noqa: F811
    assert next(iter(house.documents())) == POWER_SETUP_KEY
    assert house.documents(Pipe.SHOW) == {}
    assert DOCUMENT_STREAM == "KV_desired_display"
