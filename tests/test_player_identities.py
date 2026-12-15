"""Which Player a token names, kept between the commits that change it (central/infra/player_identities.py).

The unit half drives the wakes by hand; the database half enrolls, re-enrolls and retires real Players
with the cache listening on the test database, and holds that every change is heard before its token
is asked again.

Mutation probes: keep an answer while not listening -> `test_nothing_is_kept_while_not_listening`;
serve a kept answer after a wake -> `test_a_wake_drops_what_was_kept`; keep an answer read across a
wake -> `test_an_answer_read_while_a_wake_came_is_not_kept`; keep a refusal ->
`test_a_refusal_is_never_kept`; drop `notify_identity_changed_in` from enrolment or retirement -> the
database tests' old token is still served.
"""
from __future__ import annotations

import asyncio
import time

import pytest
from support.devices import node_of
from test_registry import enroll

from central.infra.commit_wakes import CommitWakes
from central.infra.player_identities import (
    IDENTITIES_KEPT,
    PLAYER_IDENTITY_CHANNEL,
    PlayerIdentities,
)
from central.registry import RegistryError

TOKEN = "t" * 40


class Lookup:
    """The Registry's `authenticate` as a test drives it: each call counted, its answer or refusal set."""

    def __init__(self) -> None:
        self.calls = 0
        self.answer: dict | None = {"id": "p-1", "authority_epoch": 1}
        self.during = lambda: None

    def __call__(self, token: str) -> dict:
        self.calls += 1
        self.during()
        if self.answer is None:
            raise RegistryError("unauthorized", 401)
        return dict(self.answer)


def _identities(listening: bool = True) -> tuple[PlayerIdentities, Lookup, CommitWakes]:
    lookup, wakes = Lookup(), CommitWakes((PLAYER_IDENTITY_CHANNEL,), "photo-wall-test")
    if listening:
        wakes._connected()
    return PlayerIdentities(lookup, wakes), lookup, wakes


def test_a_kept_answer_is_served_without_asking_again():
    identities, lookup, _ = _identities()
    assert identities.authenticate(TOKEN) == {"id": "p-1", "authority_epoch": 1}
    assert identities.authenticate(TOKEN) == {"id": "p-1", "authority_epoch": 1}
    assert lookup.calls == 1


def test_nothing_is_kept_while_not_listening():
    identities, lookup, wakes = _identities(listening=False)
    identities.authenticate(TOKEN)
    identities.authenticate(TOKEN)
    assert lookup.calls == 2
    wakes._connected()
    identities.authenticate(TOKEN)
    wakes._disconnected()        # a NOTIFY may be lost now: what was kept is not served
    identities.authenticate(TOKEN)
    assert lookup.calls == 4


def test_a_wake_drops_what_was_kept():
    identities, lookup, wakes = _identities()
    identities.authenticate(TOKEN)
    lookup.answer = {"id": "p-1", "authority_epoch": 2}
    wakes.wake()
    assert identities.authenticate(TOKEN)["authority_epoch"] == 2
    assert lookup.calls == 2


def test_an_answer_read_while_a_wake_came_is_not_kept():
    identities, lookup, wakes = _identities()
    lookup.during = wakes.wake
    identities.authenticate(TOKEN)
    lookup.during = lambda: None
    identities.authenticate(TOKEN)
    assert lookup.calls == 2


def test_a_refusal_is_never_kept():
    identities, lookup, _ = _identities()
    lookup.answer = None
    for _ in range(2):
        with pytest.raises(RegistryError, match="unauthorized"):
            identities.authenticate(TOKEN)
    assert lookup.calls == 2


def test_a_kept_answer_is_a_copy():
    identities, _, _ = _identities()
    identities.authenticate(TOKEN)["id"] = "changed"
    assert identities.authenticate(TOKEN)["id"] == "p-1"


def test_past_the_bound_everything_kept_is_dropped():
    identities, lookup, _ = _identities()
    for n in range(IDENTITIES_KEPT + 1):
        identities.authenticate(f"{n:040d}")
    identities.authenticate(f"{0:040d}")
    assert lookup.calls == IDENTITIES_KEPT + 2


# --- On the test database: every change to which Player a token names is heard. -----------------

def _listening(registry, body):
    """Run `body(identities)` in a thread while the identities' LISTEN is up on the test database."""
    async def run():
        identities = PlayerIdentities(registry.authenticate,
                                      CommitWakes((PLAYER_IDENTITY_CHANNEL,), "photo-wall-test"))
        task = asyncio.create_task(identities.wakes.listen(registry.db.dsn))
        try:
            while not identities.wakes.listening:
                await asyncio.sleep(0.01)
            return await asyncio.to_thread(body, identities)
        finally:
            task.cancel()

    return asyncio.run(run())


def _heard(identities, seen: int) -> None:
    """Until the identities heard a wake past `seen` (the NOTIFY arrives on its own connection)."""
    deadline = time.monotonic() + 10
    while identities.wakes.count() == seen:
        assert time.monotonic() < deadline, "the change was never heard"
        time.sleep(0.01)


def test_a_reenrolment_refuses_the_old_token_once_heard(registry):
    def body(identities):
        identity, _, request = enroll(registry)
        assert identities.authenticate(identity["token"])["id"] == identity["player_id"]
        seen = identities.wakes.count()
        rotated, _, _ = enroll(registry, device_id=request.device_id)
        _heard(identities, seen)
        with pytest.raises(RegistryError, match="unauthorized"):
            identities.authenticate(identity["token"])
        assert identities.authenticate(rotated["token"])["authority_epoch"] == identity["authority_epoch"] + 1

    _listening(registry, body)


def test_a_retirement_refuses_the_token_once_heard(registry):
    def body(identities):
        identity, _, _ = enroll(registry)
        assert identities.authenticate(identity["token"])["id"] == identity["player_id"]
        seen = identities.wakes.count()
        registry.retire(node_of(registry, identity["player_id"]), by="console")
        _heard(identities, seen)
        with pytest.raises(RegistryError, match="unauthorized"):
            identities.authenticate(identity["token"])

    _listening(registry, body)
