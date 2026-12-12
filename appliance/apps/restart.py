"""A person's Restart of the Player between the bus and the broker's loop (decision 0038).

The bus method is answered on the session's thread, at once; every effect (the journal, systemctl)
is the loop's (`broker_runner.BrokerLoop`). `RestartAsks` stands between them: the one slot an ask
waits in. It judges the whole ask from what it holds (contracts/node_player.py, the order of
judging), so one ask delivered twice, or a late one naming a run that is gone, starts nothing.
"""
from __future__ import annotations

from threading import Lock
from typing import NamedTuple

from appliance.apps.broker import Restart
from contracts.layers import PlayerRestartOutcome
from contracts.node_player import PlayerRestart


class CurrentPlayer(NamedTuple):
    """The Player as last stated, what an ask is judged against."""
    boot: str
    prepared: bool                  # a cold start was made this boot, so there is something to start
    run: str | None                 # the run last stated; None: none


class RestartAsks:
    """`ask` (the session's thread) answers an ask and holds an accepted one for `take` (the loop's
    thread); `settle` (the loop) ends the restart in progress. At most one is held or in progress.
    Every request id served this boot is kept; across a broker restart, the journal's newest is."""

    def __init__(self, newest: Restart | None, *, boot: str) -> None:
        """`newest`: the journal's restart when the broker started (None: none was asked this boot)."""
        self._lock = Lock()
        self._served = set() if newest is None else {newest.request_id}
        self._in_progress = newest.request_id if newest is not None and newest.in_flight else None
        self._waiting: PlayerRestart | None = None
        self._player = CurrentPlayer(boot, False, None)

    def current(self, player: CurrentPlayer) -> None:
        """The loop, every known turn."""
        with self._lock:
            self._player = player

    def ask(self, ask: PlayerRestart) -> PlayerRestartOutcome:
        """The answer, before anything is stopped; an accepted ask waits for the loop."""
        with self._lock:
            player = self._player
            if ask.request_id in self._served or ask.boot != player.boot:
                return PlayerRestartOutcome.ALREADY_DONE
            if not player.prepared:
                return PlayerRestartOutcome.PLAYER_NOT_PREPARED
            if ask.run != player.run:
                return PlayerRestartOutcome.ALREADY_DONE
            if self._in_progress is not None:
                return PlayerRestartOutcome.ANOTHER_IN_PROGRESS
            self._served.add(ask.request_id)
            self._in_progress, self._waiting = ask.request_id, ask
            return PlayerRestartOutcome.ACCEPTED

    def take(self) -> PlayerRestart | None:
        """The accepted ask the loop has not taken yet, once. None otherwise, and when the run it
        names ended meanwhile: that ask is over."""
        with self._lock:
            waiting, self._waiting = self._waiting, None
            if waiting is not None and waiting.run != self._player.run:
                self._in_progress = None
                return None
            return waiting

    def settle(self, request_id: str) -> None:
        """The restart `request_id` asked for is over (started, or failed). Nothing for any other
        request, or while one waits for the loop."""
        with self._lock:
            if request_id == self._in_progress and self._waiting is None:
                self._in_progress = None


__all__ = ["CurrentPlayer", "RestartAsks"]
