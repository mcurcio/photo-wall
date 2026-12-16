"""Which Player a token names, kept in Central's web process between the commits that change it.

Every Player request names its Player by its token (`Registry.authenticate`), and the Player asks the
time once a second (player/service.py `_time_loop`): one database transaction a second per Pi for an
answer that changes only when a Player enrolls or its Node retires (2026-12-15: 300 of a quiet
install's ~500 statements a minute). `PlayerIdentities` keeps each answer until one of those commits.

The event: a transaction that changes which Player a token names or that Player's authority epoch
(`notify_identity_changed_in`: the Registry's enrolment and retirement, the only writers of
`players.token_hash`, `players.authority_epoch` and `devices.retired_at`). PostgreSQL sends the NOTIFY
only when the transaction commits; every Central process hears it on its own LISTEN
(central/infra/commit_wakes.py `CommitWakes`), whichever process wrote.

An answer is kept with the wake count it was read at and served only while that count stands and the
LISTEN is up: a NOTIFY sent while none listened is lost, so a lost connection serves nothing kept, and
its reconnect wakes (moving the count) before anything is kept again. An answer read while a wake came
is not kept. A refusal (401) is never kept: it is asked of the database each time.
"""
from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable
from typing import Any, Final

from central.infra.commit_wakes import CommitWakes

PLAYER_IDENTITY_CHANNEL: Final = "photo_wall_player_identity"     # payload: empty (every Player)
IDENTITIES_KEPT: Final = 1024   # past this many tokens, everything kept is dropped (a fleet is far smaller)


def notify_identity_changed_in(conn: Any) -> None:
    """Drop every Central's kept Player identities when the caller's transaction commits."""
    conn.execute("SELECT pg_notify(%s, '')", (PLAYER_IDENTITY_CHANNEL,))


class PlayerIdentities:
    """`authenticate(token)`: `lookup(token)`'s answer (the Registry's, which raises a refusal), kept
    per token digest between `wakes`' counts while `wakes` listens."""

    def __init__(self, lookup: Callable[[str], dict], wakes: CommitWakes) -> None:
        self._lookup, self.wakes = lookup, wakes
        self._lock = threading.Lock()
        self._kept: dict[str, tuple[int, dict]] = {}

    def authenticate(self, token: str) -> dict:
        key = hashlib.sha256(token.encode()).hexdigest()
        seen = self.wakes.count()
        if self.wakes.listening:
            with self._lock:
                kept = self._kept.get(key)
            if kept is not None and kept[0] == seen:
                return dict(kept[1])
        identity = self._lookup(token)
        if self.wakes.listening and self.wakes.count() == seen:
            with self._lock:
                if len(self._kept) >= IDENTITIES_KEPT:
                    self._kept.clear()
                self._kept[key] = (seen, dict(identity))
        return identity


__all__ = ["IDENTITIES_KEPT", "PLAYER_IDENTITY_CHANNEL", "PlayerIdentities", "notify_identity_changed_in"]
