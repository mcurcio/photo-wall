"""The broker's statement of the Player as its node feed carries it (`appliance.kernel.app_facts`
PLAYER_STATED), for the tests of its readers: the card's chooser and its runner."""
from __future__ import annotations

from collections.abc import Sequence

from appliance.feed import Feed, answer_feed_read
from appliance.kernel.app_facts import PLAYER_STATED


def statement(state: str = "running", run: dict | None = None, *notes: str, since: int | None = None,
              why: str = "ended", frames: Sequence[dict] = ()) -> dict:
    """A PlayerStated document (`why` counts for a stopped Player alone)."""
    return {"state": state, "why": why if state == "stopped" else None, "notes": list(notes), "run": run,
            "since_ms": since, "frames": list(frames)}


class BrokerPages:
    """The broker's side of its feed socket, without the socket: every page answered from `feed` with
    the Player as stated now (`state` states a change)."""

    def __init__(self, feed: Feed) -> None:
        self.feed, self.document = feed, statement("starting_up")

    def state(self, state: str, run: dict | None, *notes: str) -> None:
        self.document = statement(state, run, *notes)

    def answer(self, request: dict) -> dict:
        return {"accepted": True, **answer_feed_read(self.feed, request), PLAYER_STATED: self.document}
