"""Settings › Notifications' routes, and each kind of message on the wire (decision 0050).

Mutation probes: answer the address -> the secret row fails; log httpx's request line -> the log row
fails; follow a redirect -> its row fails."""
from __future__ import annotations

import asyncio
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from test_registry import ADMIN

from central.app import create_app
from central.infra.message_sender import HttpMessageSender
from central.problems.model import Message, Sent

AUTH = {"Authorization": f"Bearer {ADMIN}"}
PAGE = "/v1/operator/notifications"
DISCORD = "https://discord.com/api/webhooks/123/secret-token"
BEGAN = Message("began", "Küche is not showing a picture", "Open the Frame's page.", "https://wall.example/#/wall")


class Sender:
    def __init__(self) -> None:
        self.sent: list = []
        self.answer = Sent("sent", True)

    async def send(self, kind, address, message) -> Sent:
        self.sent.append((kind, address, message.kind))
        return self.answer


@pytest.fixture
def page(registry):
    sender = Sender()
    with TestClient(create_app(registry.db, registry.clock, ADMIN, run_scheduler=False, message_sender=sender)) as client:
        yield client, sender


def test_a_fresh_house_has_the_defaults_and_nobody_to_tell(page):
    client, _ = page
    assert client.get(PAGE, headers=AUTH).json() == {
        "settings": {"tell_after_minutes": 15, "quiet_during_night_off": True, "tell_when_over": True},
        "channels": [], "problems": []}
    assert client.get(PAGE).status_code == 401
    assert client.post(PAGE + "/channels", json={}).status_code == 401


def test_a_channel_is_added_tested_changed_and_removed_and_its_address_never_comes_back(page, caplog):
    client, sender = page
    answers = [client.post(PAGE + "/channels", headers=AUTH, json={"kind": "discord", "name": " Phone ", "address": DISCORD})]
    channel = answers[0].json()["channels"][0]
    assert (channel["name"], channel["host"], channel["enabled"], channel["last_outcome"]) == ("Phone", "discord.com", True, None)
    path = f"{PAGE}/channels/{channel['id']}"
    answers.append(client.post(path + "/test", headers=AUTH))
    assert (answers[-1].json()["sent"], sender.sent) == (True, [("discord", DISCORD, "test")])
    sender.answer = Sent("status-404", False)
    answers.append(client.post(path + "/test", headers=AUTH))
    assert (answers[-1].json()["sent"], answers[-1].json()["outcome"]) == (False, "status-404")
    answers.append(client.get(PAGE, headers=AUTH))
    assert answers[-1].json()["channels"][0]["last_outcome"] == "status-404"
    answers.append(client.put(path, headers=AUTH, json={"name": "Study", "enabled": False}))
    assert answers[-1].json()["channels"][0]["name"] == "Study"
    answers.append(client.delete(path, headers=AUTH))
    assert answers[-1].json()["channels"] == []
    assert all(answer.status_code == 200 for answer in answers)
    assert not any("secret-token" in answer.text for answer in answers) and "secret-token" not in caplog.text


def test_a_refusal_says_which_and_never_the_address(page):
    client, _ = page
    refused = client.post(PAGE + "/channels", headers=AUTH, json={"kind": "discord", "name": "x", "address": "https://example.org/secret"})
    assert (refused.status_code, refused.json()) == (422, {"error": "not-a-discord-webhook"})
    for number in range(10):
        client.post(PAGE + "/channels", headers=AUTH, json={"kind": "ntfy", "name": f"n{number}", "address": "https://ntfy.sh/t"})
    full = client.post(PAGE + "/channels", headers=AUTH, json={"kind": "ntfy", "name": "eleventh", "address": "https://ntfy.sh/t"})
    assert (full.status_code, full.json()) == (409, {"error": "too-many-channels"})


def test_the_choices_are_kept_and_bounded(page):
    client, _ = page
    choices = {"tell_after_minutes": 5, "quiet_during_night_off": False, "tell_when_over": False}
    assert client.put(PAGE + "/settings", headers=AUTH, json=choices).json()["settings"] == choices
    assert client.get(PAGE, headers=AUTH).json()["settings"] == choices
    assert client.put(PAGE + "/settings", headers=AUTH, json={**choices, "tell_after_minutes": 0}).status_code == 422


def sent_to(kind, address, message, answer) -> tuple[Sent, list[httpx.Request]]:
    asked: list[httpx.Request] = []

    def far_end(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return asyncio.run(HttpMessageSender(transport=httpx.MockTransport(far_end)).send(kind, address, message)), asked


def test_a_far_end_that_keeps_the_line_open_is_given_up(monkeypatch):
    monkeypatch.setattr("central.infra.message_sender.SEND_SECONDS", 0.05)

    async def never(_request: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        raise AssertionError
    sent = asyncio.run(asyncio.wait_for(
        HttpMessageSender(transport=httpx.MockTransport(never)).send("webhook", "https://far.example/", BEGAN), 5))
    assert sent == Sent("no-answer", None)


def test_what_each_kind_of_channel_is_sent():
    import json
    sent, [asked] = sent_to("discord", DISCORD, BEGAN, httpx.Response(204))
    assert sent == Sent("sent", True) and str(asked.url) == DISCORD
    assert json.loads(asked.content) == {"allowed_mentions": {"parse": []},
        "content": "**Küche is not showing a picture**\nOpen the Frame's page.\nhttps://wall.example/#/wall"}
    _, [asked] = sent_to("ntfy", "https://ntfy.example/base/topic", BEGAN, httpx.Response(200))
    assert str(asked.url) == "https://ntfy.example/base/"
    assert json.loads(asked.content) == {"topic": "topic", "title": BEGAN.title, "message": BEGAN.text, "priority": 4,
                                         "click": BEGAN.link}
    _, [asked] = sent_to("webhook", "https://example.org/hook?key=1", BEGAN, httpx.Response(200))
    assert json.loads(asked.content) == {"kind": "began", "title": BEGAN.title, "text": BEGAN.text, "link": BEGAN.link}


@pytest.mark.parametrize(("answer", "expected"), [
    (httpx.Response(302, headers={"location": "https://elsewhere.example/"}), Sent("status-302", False)),
    (httpx.Response(404, text="secret detail"), Sent("status-404", False)),
    (httpx.ConnectError("no route"), Sent("no-answer", False)), (httpx.ReadTimeout("slow"), Sent("no-answer", None))])
def test_how_a_send_ends(answer, expected):
    sent, asked = sent_to("webhook", "https://example.org/hook", BEGAN, answer)
    assert sent == expected and len(asked) == 1


def test_no_log_line_holds_an_address(caplog):
    with caplog.at_level(logging.INFO):
        sent_to("discord", DISCORD, BEGAN, httpx.Response(500))
    assert "secret-token" not in caplog.text
