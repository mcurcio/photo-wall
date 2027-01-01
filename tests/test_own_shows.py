"""A Node's own show at Central (decision 0063): a person picks a saved Photo source for a Node, and Central
sends that Node's Content what it needs, once, whenever the Content states it holds another.

Mutation probes: drop `_answered` in the sender -> the same setup is sent twice before the Node states it, fails;
send to a Node that stated nothing -> the key goes to one with no Content, fails; leave `query` out of the
head check -> a draft can be picked, fails; drop `revise_source_in` -> a source saved again is not sent, fails.
"""
from __future__ import annotations

import asyncio
import logging

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from support.node_statements import central_mirror
from support.photo_pools import FIXTURE_CONNECTION
from test_photo_library_store import RecordingLibraryQueue
from test_registry import ADMIN, enroll, frame
from test_source_names import Names

from central.app import create_app
from central.db import ProcessTransactionClock
from central.infra.commit_wakes import CommitWakes
from central.infra.fit_settings_store import PgFitSettings
from central.infra.own_show_sender import OwnShowSender
from central.infra.own_show_store import PgOwnShows
from central.infra.own_show_wakes import OWN_SHOWS_CHANNEL
from central.infra.photo_library_store import PgPhotoLibrary
from central.own_shows.model import OwnShowChoice
from central.photo_library.media_service import MediaService
from central.photo_library.own_show import decode_own_setup, setup_digest
from central.source_names import SourceInUse
from central.wall_plan.fit_settings import FitSettings
from contracts.own_show import (
    CONTENT_COMPONENT,
    CONTENT_LINE,
    CONTENT_STATUS_KEY,
    SETUP_METHOD,
    ContentStatus,
    encode_content_status,
)
from nodeapi.buffers import state_prefix, state_stream
from nodeapi.epoch import Token
from nodeapi.pull import Read

HEADERS = {"Authorization": "Bearer " + ADMIN}
KEY = "PUBLIC-FIXTURE-KEY-1234"


class House:
    """A Node with a Frame on its first Output, a saved source, and its Content as a list of what it is sent."""

    def __init__(self, registry) -> None:
        self.registry, self.names = registry, Names(registry)
        self.names.save("family")
        identity, _, request = enroll(registry)
        self.player_id, self.device_id = identity["player_id"], request.device_id
        frame(registry)
        registry.bind("portrait", self.device_id, "HDMI-A-1", expected_generation=0, by="console")
        self.shows = PgOwnShows(registry.db, times=ProcessTransactionClock(registry.clock))
        self.sender = OwnShowSender(registry.db, self, CommitWakes((OWN_SHOWS_CHANNEL,), "photo-wall-own-shows"))
        self.sent: list[bytes] = []
        self.away = self.refuses = self.older = False
        self._seq = 0

    async def call(self, device_id, component, method, payload, *, timeout):
        assert (device_id, component, method) == (self.device_id, CONTENT_COMPONENT, SETUP_METHOD)
        if self.away:
            return None
        self.sent.append(payload)
        if self.refuses or (self.older and b'"media":' in payload):
            return b""
        return encode_content_status(ContentStatus(setup=setup_digest(payload), state="looking"))

    def says(self, status: ContentStatus) -> None:
        self._seq += 1
        central_mirror().device(self.device_id).stated(state_stream(CONTENT_LINE), (
            Read(Token("epoch", self._seq), state_prefix(CONTENT_LINE) + CONTENT_STATUS_KEY, {},
                 encode_content_status(status)),))

    def holds(self) -> None:
        self.says(ContentStatus(setup=setup_digest(self.sent[-1]), state="holding", photos=12))

    def look(self) -> int:
        """How many setups one look sent."""
        before = len(self.sent)
        asyncio.run(self.sender.look())
        return len(self.sent) - before


@pytest.fixture
def house(registry):
    return House(registry)


def test_a_picked_source_is_sent_once_with_all_the_node_needs(house, caplog):
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=90), by="console")
    caplog.set_level(logging.DEBUG)
    assert house.look() == 0                 # its Content has said nothing: an older release, or not reached yet
    house.says(ContentStatus())
    assert (house.look(), house.look()) == (1, 0)
    setup = decode_own_setup(house.sent[0])
    assert (setup.player_id, setup.seconds, setup.query.connection_ref) == (house.player_id, 90, FIXTURE_CONNECTION)
    assert [(each.binding.frame_id, each.binding.output_id) for each in setup.frames] == [("portrait", "HDMI-A-1")]
    assert setup.library.api_key.get_secret_value() == KEY and KEY not in caplog.text and KEY not in repr(setup)
    house.holds()
    assert house.look() == 0


def test_a_node_that_starts_again_is_sent_its_setup_again(house):
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    house.says(ContentStatus())
    house.look()
    house.says(ContentStatus())              # it started again before it stated the setup it took
    assert house.look() == 1 and house.sent[0] == house.sent[1]


def test_a_node_that_does_not_answer_is_asked_at_the_next_look(house):
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    house.says(ContentStatus())
    house.away = True
    assert house.look() == 0
    house.away = False
    assert house.look() == 1


def test_a_node_that_refuses_it_is_not_sent_the_key_again_until_it_says_something_new(house):
    """Mutation probe: remember only a setup taken."""
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    house.says(ContentStatus())
    house.refuses = True
    assert (house.look(), house.look(), house.look()) == (1, 0, 0)
    house.says(ContentStatus())
    assert house.look() == 1


def test_a_node_of_an_older_release_is_sent_its_setup_without_the_media_service(house):
    """As after going back a release. Mutation probe: never leave the word out."""
    service = MediaService(url="http://media.test:8095", key=SecretStr("synthetic-media-service-key"))
    house.sender = OwnShowSender(house.registry.db, house, CommitWakes((OWN_SHOWS_CHANNEL,), "photo-wall-own-shows"), service)
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    house.says(ContentStatus())
    house.older = True
    assert [house.look() for _ in range(3)] == [1, 1, 0]
    assert [decode_own_setup(each).media for each in house.sent] == [service, None]
    house.holds()
    assert house.look() == 0
    house.older = False                      # updated, so started again
    house.says(ContentStatus())
    assert house.look() == 1 and decode_own_setup(house.sent[-1]).media == service
    house.holds()
    assert house.look() == 0


def test_each_part_of_a_setup_wakes_the_sender_when_it_changes(house):
    """Mutation probe: leave `notify_own_shows_in` out of any one writer."""
    clock = ProcessTransactionClock(house.registry.clock)
    library = PgPhotoLibrary(house.registry.db, times=clock, queue=RecordingLibraryQueue())
    with psycopg.connect(house.registry.db.dsn, autocommit=True) as listening:
        listening.execute(f"LISTEN {OWN_SHOWS_CHANNEL}")
        for change in (
                lambda: house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console"),
                lambda: PgFitSettings(house.registry.db, times=clock).save_fit_settings(FitSettings(crop_limit=.2), by="console"),
                lambda: library.provision_connection("http://photos.example", SecretStr("another-key"))):
            change()
            assert len(list(listening.notifies(timeout=2, stop_after=1))) == 1


def test_what_the_setup_is_made_of_is_sent_when_it_changes(house):
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    house.says(ContentStatus())
    house.look()
    house.holds()
    house.names.save("family", editing="family:1", favourites=True)
    assert house.look() == 1 and decode_own_setup(house.sent[-1]).query.favourites_only
    assert house.shows.own_show(house.device_id).choice.source_ref == "family:2"
    house.holds()
    house.names.save("ours", editing="family:2")
    assert house.look() == 1 and house.shows.own_show(house.device_id).source_name == "ours"
    house.holds()
    house.registry.unbind("portrait", expected_generation=1, by="console")
    assert house.look() == 1 and decode_own_setup(house.sent[-1]) is None     # no Frame: it holds no key


def test_a_node_is_given_its_own_address_for_the_library_when_the_deployment_sets_one(house):
    """Central's may be a name that only its cluster resolves. Mutation probe: read `url` alone."""
    library = PgPhotoLibrary(house.registry.db, times=ProcessTransactionClock(house.registry.clock),
                             queue=RecordingLibraryQueue())
    library.provision_connection("http://immich.cluster", SecretStr(KEY))
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    house.says(ContentStatus())
    assert house.look() == 1 and decode_own_setup(house.sent[-1]).library.base_url == "http://immich.cluster/api"
    house.holds()
    library.provision_connection("http://immich.cluster", SecretStr(KEY), "https://photos.example")
    assert house.look() == 1 and decode_own_setup(house.sent[-1]).library.base_url == "https://photos.example/api"


def test_stopping_takes_it_back(house):
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    house.says(ContentStatus())
    house.look()
    house.holds()
    house.shows.stop(house.device_id)
    assert house.look() == 1 and house.sent[-1] == b"null"


def test_a_source_a_node_shows_cannot_be_deleted(house):
    house.shows.keep(house.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
    with pytest.raises(SourceInUse) as error:
        house.names.service.delete("family", 1, by="console")
    assert error.value.details == {"node_ids": (house.device_id,)}
    house.registry.unbind("portrait", expected_generation=1, by="console")
    house.registry.retire(house.device_id, by="console")
    assert house.names.service.delete("family", 1, by="console")["deleted"]


def test_the_routes_pick_read_and_stop_it(house):
    path = f"/v1/operator/node/devices/{house.device_id}/own-show"
    app = create_app(house.registry.db, house.registry.clock, ADMIN, run_scheduler=False)
    with TestClient(app, headers=HEADERS) as client:
        assert client.get(path, headers={"Authorization": ""}).status_code in (401, 403)
        assert client.get(path).json() == {"device_id": house.device_id, "choice": None, "source_name": None, "held": None}
        kept = client.put(path, json={"source_ref": "family:1", "seconds": 45})
        assert kept.json() == {"device_id": house.device_id, "choice": {"source_ref": "family:1", "seconds": 45},
                               "source_name": "family", "held": None}
        assert KEY not in kept.text
        assert client.put(path, json={"source_ref": "other:1", "seconds": 45}).json() == {"error": "unknown-source"}
        assert client.put(path, json={"source_ref": "family:1", "seconds": 1}).status_code == 422
        assert client.get(path.replace(house.device_id, "device-none")).status_code == 404
        assert client.delete(path).json()["choice"] is None
    with house.registry.db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM own_shows").fetchone()["n"] == 0
