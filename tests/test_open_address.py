"""An open address (decision 0068): the http addresses the deployment says ask nobody, at the HTTP
boundary against the production `create_app` with a provider configured. What opens one (its exact
`Host` and nothing else), what it may do, which writes it refuses, and that every other address
still asks."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from operator_provider_fake import FakeProvider

from central.app import create_app
from central.operator_access import policy
from central.operator_access.settings import open_addresses_in
from central.operator_auth import ACCESS_PATH, SESSION_PATH, SIGN_IN_PATH

ADMIN = "test-operator-" + "x" * 40
OPEN = "http://10.20.30.40:8000"
OPEN_HOST = "10.20.30.40:8000"
NAME = "https://wall.example.net"
MARK = {"X-Photo-Wall-Console": "1"}
READ = "/v1/operator/inventory"
HOUSE = "/v1/operator/house"
HOUSE_BODY = {"time": {"zone": "Europe/London", "place": None}, "units": "in", "clock": "12h"}


@pytest.fixture
def client(registry):
    provider = FakeProvider(clock=registry.clock)
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False, oidc=provider.settings(),
                     identity_provider=provider, open_addresses=frozenset({OPEN}))
    with TestClient(app) as client:
        yield client


def write(client, **headers):
    sent = {"Host": OPEN_HOST, "Origin": OPEN, **MARK, **headers}
    return client.put(HOUSE, json=HOUSE_BODY, headers={k: v for k, v in sent.items() if v is not None})


# ---- what opens it ----

def test_the_open_address_asks_nobody_and_says_so(client):
    here = {"Host": OPEN_HOST}
    assert client.get(READ, headers=here).status_code == 200
    assert client.get(SIGN_IN_PATH, headers=here).json() == {"method": "open"}
    assert client.get(SESSION_PATH, headers=here).json() == {
        "method": "open", "name": None, "roles": ["owner"], "provider": None}
    # How the deployment lets people in everywhere else is still the provider.
    assert client.get(ACCESS_PATH, headers=here).json()["method"] == "provider"


@pytest.mark.parametrize("headers", [
    {"Host": "wall.example.net"},
    {"Host": "10.20.30.40"},            # the port is part of the address
    {"Host": "10.20.30.40:8001"},
    {"Host": "10.20.30.40:8000:80"},
    {"Host": "10.20.30.40:8000.evil.example"},
    {"Host": "wall.example.net", "X-Forwarded-Host": OPEN_HOST},
    {"Host": "wall.example.net", "Forwarded": f"host={OPEN_HOST}"},
    {"Host": "wall.example.net", "Origin": OPEN, "Referer": OPEN + "/"},
])
def test_every_other_address_still_asks_whatever_else_the_request_says(client, headers):
    assert client.get(READ, headers=headers).status_code == 401
    assert client.get(SIGN_IN_PATH, headers=headers).json()["method"] == "provider"


def test_two_host_headers_open_nothing():
    addresses = frozenset({OPEN})
    assert policy.open_origin([OPEN_HOST], addresses) == OPEN
    assert policy.open_origin([OPEN_HOST, "wall.example.net"], addresses) is None
    assert policy.open_origin([], addresses) is None


def test_a_wrong_bearer_is_refused_there_too(client):
    headers = {"Host": OPEN_HOST, "Authorization": "Bearer " + "w" * 40}
    assert client.get(READ, headers=headers).status_code == 401


# ---- writes ----

def test_the_consoles_own_page_writes_and_is_recorded_as_the_console(client, registry):
    response = write(client)
    assert response.status_code == 200, response.text
    with registry.db.transaction() as conn:
        rows = conn.execute("SELECT changed_by FROM singletons WHERE name = 'house'").fetchall()
    assert [row["changed_by"] for row in rows] == ["console"]


@pytest.mark.parametrize("headers, error", [
    ({"X-Photo-Wall-Console": None}, "request_unmarked"),
    ({"Origin": None}, "origin_mismatch"),
    ({"Origin": "https://evil.example"}, "origin_mismatch"),
    ({"Origin": NAME}, "origin_mismatch"),
    ({"Sec-Fetch-Site": "cross-site"}, "origin_mismatch"),
])
def test_a_page_of_another_site_cannot_write_there(client, headers, error):
    response = write(client, **headers)
    assert response.status_code == 403 and response.json()["error"] == error


# ---- the setting ----

def test_the_setting_reads_http_origins_and_is_empty_by_default():
    assert open_addresses_in({}) == frozenset()
    assert open_addresses_in({"PHOTO_WALL_OPEN_ADDRESSES": " http://10.20.30.40:8000, http://Wall:80 ,"}) == {
        OPEN, "http://wall"}


@pytest.mark.parametrize("stated", ["10.20.30.40:8000", "https://10.20.30.40", OPEN + "/", "http://", "*"])
def test_an_address_that_is_not_an_http_origin_stops_central(stated):
    with pytest.raises(ValueError, match="PHOTO_WALL_OPEN_ADDRESSES"):
        open_addresses_in({"PHOTO_WALL_OPEN_ADDRESSES": stated})


def test_the_consoles_own_name_can_never_be_opened():
    with pytest.raises(ValueError, match="PHOTO_WALL_CONSOLE_URL"):
        open_addresses_in({"PHOTO_WALL_OPEN_ADDRESSES": "http://wall.example.net",
                           "PHOTO_WALL_CONSOLE_URL": NAME + "/"})
