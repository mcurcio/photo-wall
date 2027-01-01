"""The media service (decision 0069): what Central offers the Nodes, and the service's own program."""
from __future__ import annotations

import asyncio
import socket

import pytest

from central.photo_library.media_service import media_service_from
from media.work import service

KEY = "synthetic-media-service-key"
OFFER = {"PHOTO_WALL_MEDIA_SERVICE_URL": "http://media.test:8095", "PHOTO_WALL_MEDIA_SERVICE_KEY": KEY}
RUN = {"PHOTO_WALL_IMMICH_URL": "http://immich.test", "PHOTO_WALL_IMMICH_API_KEY": "synthetic-immich-key",
       "PHOTO_WALL_MEDIA_SERVICE_KEY": KEY}


def no_file(path: str) -> str:
    raise FileNotFoundError(path)


def test_central_offers_the_service_it_is_told_of():
    offered = media_service_from(OFFER, no_file)
    assert offered is not None and (offered.url, offered.key.get_secret_value()) == ("http://media.test:8095", KEY)
    by_file = {"PHOTO_WALL_MEDIA_SERVICE_URL": offered.url, "PHOTO_WALL_MEDIA_SERVICE_KEY_FILE": "/run/secrets/media"}
    assert media_service_from(by_file, lambda path: KEY + "\n" if path == "/run/secrets/media" else "") == offered
    assert media_service_from({}, no_file) is None


@pytest.mark.parametrize("changes", [
    {"PHOTO_WALL_MEDIA_SERVICE_KEY": ""}, {"PHOTO_WALL_MEDIA_SERVICE_KEY": "short"},
    {"PHOTO_WALL_MEDIA_SERVICE_KEY": "with a space in the key"}, {"PHOTO_WALL_MEDIA_SERVICE_KEY_FILE": "/both"},
    {"PHOTO_WALL_MEDIA_SERVICE_KEY": "", "PHOTO_WALL_MEDIA_SERVICE_KEY_FILE": "/missing"},
    {"PHOTO_WALL_MEDIA_SERVICE_URL": "media.test"},
    {"PHOTO_WALL_MEDIA_SERVICE_URL": "http://media:port"}, {"PHOTO_WALL_MEDIA_SERVICE_URL": "http://[fe80::1"}])
def test_a_service_set_wrong_is_not_offered_and_the_log_names_no_key(changes, caplog):
    given = {**OFFER, **changes}
    assert media_service_from(given, no_file) is None
    assert "media service not offered" in caplog.text
    assert not [value for value in (given["PHOTO_WALL_MEDIA_SERVICE_KEY"],) if value and value in caplog.text]


@pytest.mark.parametrize("changes", [
    {"PHOTO_WALL_IMMICH_URL": ""}, {"PHOTO_WALL_MEDIA_SERVICE_KEY": ""}, {"PHOTO_WALL_MEDIA_SERVICE_AT_ONCE": "0"},
    {"PHOTO_WALL_MEDIA_SERVICE_AT_ONCE": "many"}, {"PHOTO_WALL_MEDIA_SERVICE_CLIPS_MB": "-1"},
    {"PHOTO_WALL_MEDIA_SERVICE_CLIPS": "/dev/null/clips"}])
def test_the_program_does_not_start_on_a_setting_that_is_missing_or_wrong(changes, monkeypatch):
    monkeypatch.setattr(service, "Preparer", lambda: None)           # as where there is an ffmpeg
    with pytest.raises(ValueError) as refused:
        service.door_from({**RUN, **changes})
    assert KEY not in str(refused.value) and "synthetic-immich-key" not in str(refused.value)


def test_the_program_answers_who_has_its_key():
    async def go() -> None:
        listener = socket.create_server(("127.0.0.1", 0))
        serving = asyncio.ensure_future(service.door_from(RUN).serve(listener))
        for key, status in ((KEY, b"413"), ("another-synthetic-key", b"401")):
            reader, writer = await asyncio.open_connection(*listener.getsockname())
            writer.write(b"POST /v1/picture HTTP/1.1\r\nAuthorization: Bearer %s\r\n\r\n" % key.encode())
            assert (await reader.readline()).split()[1] == status
            writer.close()
        serving.cancel()

    asyncio.run(go())
