"""What Central asks a Pi to keep for its displays (decision 0060), as the worker's source projects it, and
which Pis have not taken it (GET /v1/operator/pictures/unreached)."""
from __future__ import annotations

import asyncio

from support.node_statements import on_the_hub, read_by_central, says
from support.trial_bus import worker_trials
from test_display_identity import AUTH, NO_SERIAL, SERIAL_DISPLAY, _report, _sql
from test_display_picture_settings import (
    SERIAL,
    _begin,
    _bound,
    _client,
    _done,
    _hardware,
    _picture,
    _picture_report,
    _software,
)

from central.content_catalog.catalog import device_id_for_serial
from central.db import DatabaseTransactionClock
from central.infra.display_store import DOCUMENT_STREAM, DisplayDocuments, DisplayWakes
from central.infra.node_link_store import PgLinkStores
from contracts.node_kept_pictures import (
    KEPT_PICTURES_KEY,
    KeptPicture,
    decode_kept_pictures,
    encode_kept_pictures,
)
from contracts.node_link import Pipe
from rules.kept_pictures import TRYING_SAID_SECONDS, shown_on

OTHER = "pi-other"


def _documents(registry, serial: str = SERIAL) -> dict[str, bytes]:
    source = DisplayDocuments(PgLinkStores(registry.db), DisplayWakes(), times=DatabaseTransactionClock(),
                              trials=worker_trials(registry.db)).source(serial, Pipe.FLEET)
    return dict(asyncio.run(source.documents(DOCUMENT_STREAM)))


def _asked(registry, serial: str = SERIAL) -> KeptPicture:
    [kept] = decode_kept_pictures(_documents(registry, serial)[KEPT_PICTURES_KEY]).displays
    return kept


def _takes(registry, serial: str = SERIAL) -> None:
    """The Pi states what Central asks it to keep now."""
    says(registry, serial, "display", KEPT_PICTURES_KEY, _documents(registry, serial)[KEPT_PICTURES_KEY])


def _unreached(client) -> list[tuple[str, list[str], str]]:
    response = client.get("/v1/operator/pictures/unreached", headers=AUTH)
    assert response.status_code == 200, response.text
    return [(each["device_id"], each["frame_ids"], each["why"]) for each in response.json()]


def test_what_is_kept_moves_only_with_done_and_says_while_a_change_is_tried(registry):
    """Mutation probe: ask the Pi to keep the draft -> its brightness is there before Done."""
    _bound(registry)
    first = _asked(registry)
    assert (first.output_id, first.display, first.hold, first.trying) == ("HDMI-A-1", NO_SERIAL, None, None)
    with _client(registry) as client:
        session = _begin(client)
        _hardware(client, session, "10", 46, 1)
        _software(client, session, "contrast", 114, 2)
        during = _asked(registry)
        assert during.trying is not None and during.picture == first.picture
        _sql(registry, "UPDATE displays SET picture_session = jsonb_set(picture_session, '{idle_until}', "
             "to_jsonb((picture_session->>'idle_until')::float8 + %s)) WHERE picture_session IS NOT NULL",
             (TRYING_SAID_SECONDS,))
        assert _asked(registry).trying == during.trying + 1        # a person still at it is said again
        change = _picture(registry).picture_change
        _picture_report(registry, for_change=change, presented=change)
        assert _done(client, session).status_code == 204
    after = _asked(registry)
    assert (after.trying, dict(after.picture.hardware), after.picture.software.contrast_percent) == (None, {"10": 46}, 114)
    document = _picture(registry)
    assert shown_on(document, after, trying=False, now=0.0) == document     # both say the same


def test_an_abandoned_change_is_no_longer_tried(registry):
    _bound(registry)
    with _client(registry) as client:
        _begin(client)
    _sql(registry, "UPDATE displays SET picture_session = jsonb_set(picture_session, '{idle_until}', '1')")
    assert _asked(registry).trying is None


def test_just_for_now_rides_with_its_end_and_is_gone_once_it_ended(registry):
    _bound(registry)
    _sql(registry, "INSERT INTO frame_holds (frame_id, brighter, warmer, until, created_at, created_by, changed_at, changed_by) "
         "VALUES ('kitchen', -1, 2, EXTRACT(EPOCH FROM clock_timestamp()) + 60, 1, 'central', 1, 'central')")
    kept, document = _asked(registry), _picture(registry)
    assert kept.hold is not None and (kept.hold.brighter, kept.hold.warmer) == (-1, 2)
    assert shown_on(document, kept, trying=False, now=0.0) == document      # the Pi works out what Central sends
    assert shown_on(document, kept, trying=False, now=kept.hold.until).light == kept.picture.light
    _sql(registry, "UPDATE frame_holds SET until=2")
    assert _asked(registry).hold is None


def test_a_port_whose_display_says_nothing_of_itself_keeps_nothing(registry):
    _bound(registry)
    _sql(registry, "UPDATE outputs SET display_identity=NULL")
    assert decode_kept_pictures(_documents(registry)[KEPT_PICTURES_KEY]).displays == ()


def test_a_copy_names_the_frame_whose_pi_is_away_until_it_takes_it(registry):
    """Mutation probe: compare nothing (`same_pictures` always true) -> the copy is never missing."""
    _bound(registry)
    _bound(registry, "hall", OTHER)
    _report(registry, OTHER, "HDMI-A-1", SERIAL_DISPLAY)
    for serial in (SERIAL, OTHER):
        on_the_hub(registry, serial)
        read_by_central(registry, serial)
    with _client(registry) as client:
        assert _unreached(client) == []                 # they state nothing: older releases, which follow the documents
        _takes(registry)
        _takes(registry, OTHER)
        assert _unreached(client) == []
        _sql(registry, "UPDATE displays SET software_contrast_percent=70 WHERE serial IS NULL")
        _takes(registry)
        copied = client.post("/v1/operator/frames/kitchen/picture-copies", headers=AUTH, json={"to_frames": ["hall"]})
        assert copied.status_code == 200, copied.text
        there = device_id_for_serial(OTHER)
        assert _unreached(client) == [(there, ["hall"], "waiting")]
        _takes(registry, OTHER)
        assert _unreached(client) == []
        _begin(client, "hall")
        assert _unreached(client) == []                 # what is being tried is not a change to keep
        _sql(registry, "UPDATE displays SET software_contrast_percent=60 WHERE serial IS NOT NULL")
        says(registry, OTHER, "display", KEPT_PICTURES_KEY, encode_kept_pictures(None))
        assert _unreached(client) == []                 # it could not read it, and follows the documents


