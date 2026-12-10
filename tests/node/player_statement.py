"""The broker's statement of the Player as its node feed carries it (`appliance.kernel.app_facts`
PLAYER_STATED), for the tests of its readers: the health judge and its runner."""
from __future__ import annotations

from appliance.feed import Feed, FeedEvent, answer_feed_read
from appliance.kernel.app_facts import PLAYER_STATED


def statement(state: str = "running", run: dict | None = None, *notes: str) -> dict:
    """A PlayerStated document."""
    return {"state": state, "notes": list(notes), "run": run}


def stated(state: str, run: dict | None, *notes: str) -> FeedEvent:
    """`statement` as the feed's fact."""
    return FeedEvent(0, PLAYER_STATED, statement(state, run, *notes), "node")


class BrokerPages:
    """The broker's side of its feed socket, without the socket: every page answered from `feed` with
    the Player as stated now. `state` states a change as `broker_runner.PlayerStatement` does: the
    page's document, and one fact on the feed."""

    def __init__(self, feed: Feed) -> None:
        self.feed, self.document = feed, statement("starting_up")

    def state(self, state: str, run: dict | None, *notes: str) -> None:
        self.document = statement(state, run, *notes)
        self.feed.append(PLAYER_STATED, self.document)

    def answer(self, request: dict) -> dict:
        return {"accepted": True, **answer_feed_read(self.feed, request), PLAYER_STATED: self.document}
