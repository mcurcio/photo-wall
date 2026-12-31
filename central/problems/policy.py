"""When a problem begins, ends and is told, and when a message is tried again (decision 0050): the one
home of every such rule. Pure; every time is an argument, on the database's clock.

- **Begins** at the first look that finds it wrong.
- **Before it was told**, a gap longer than GAP_SECONDS ends it without a word: it healed itself, or
  nobody could see it, and either way the clock starts again. A shorter gap does not count, so a Node
  that is healthy for a moment is still the same problem.
- **Told** once it has lasted `tell_after_minutes`, by a look that sees it wrong, unless another problem
  already explains it or it is quiet time. Once: there is no reminder.
- **After it was told**, only a known, unbroken CLEAR_SECONDS ends it, and it ended when that began. Not
  knowing never ends it.
- **Gone** (retired, removed, not placed any more) ends it without a word.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import SplitResult, urlsplit
from uuid import UUID

from central.problems.model import (
    ChannelKind,
    ChannelRefusal,
    ChannelRefused,
    Finding,
    Held,
    Look,
    NotificationSettings,
    Verdict,
)

GAP_SECONDS: Final = 120.0
CLEAR_SECONDS: Final = 1800.0
LOOK_SECONDS: Final = 60.0       # how often Central looks: precise enough for minutes
RETRY_SECONDS: Final = (30.0, 120.0, 600.0, 3600.0)     # after each failed try; the last repeats
GIVE_UP_SECONDS: Final = 86400.0
CHANNELS_MAX: Final = 10
ADDRESS_MAX: Final = 2048
_DISCORD_HOSTS: Final = frozenset({"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"})


@dataclass(frozen=True, slots=True)
class Ending:
    """An open problem that is over. `at`: when it ended; `say`: whoever was told hears that it is over."""
    id: UUID
    at: float
    say: bool


@dataclass(frozen=True, slots=True)
class Changes:
    """What one look changes: nothing in it, nothing to write. `seen`: problems wrong again after a gap;
    `away`: those not seen wrong from now on; `tell`: those to tell now, a new one by its finding alone."""
    begin: tuple[Finding, ...] = ()
    seen: tuple[UUID, ...] = ()
    away: tuple[UUID, ...] = ()
    end: tuple[Ending, ...] = ()
    tell: tuple[tuple[UUID, Finding], ...] = ()


def judge(held: Sequence[Held], look: Look, now: float, settings: NotificationSettings, *, quiet: bool) -> Changes:
    """PURE. What `look`, taken at `now`, changes of the open problems `held`."""
    begin = tuple(look.wrong[key] for key in sorted(look.wrong.keys() - {each.key for each in held}))
    seen: list[UUID] = []
    away: list[UUID] = []
    end: list[Ending] = []
    tell: list[tuple[UUID, Finding]] = []
    for each in held:
        finding = look.wrong.get(each.key)
        if finding is not None:
            if _gap(each, now) > GAP_SECONDS and each.told_at is None:
                end.append(Ending(each.id, now, say=False))      # it begins again at the next look
                continue
            if each.away_since is not None:
                seen.append(each.id)
            lasted = now - each.began_at >= settings.tell_after_minutes * 60
            if each.told_at is None and lasted and not finding.explained and not quiet:
                tell.append((each.id, finding))
            continue
        verdict = look.otherwise(each.key)
        if verdict is Verdict.GONE:
            end.append(Ending(each.id, now, say=False))
        elif each.told_at is None:
            if each.away_since is None:
                away.append(each.id)
            elif _gap(each, now) > GAP_SECONDS:
                end.append(Ending(each.id, each.away_since, say=False))
        elif verdict is Verdict.NOT_KNOWN:
            if each.away_since is not None:
                seen.append(each.id)
        elif each.away_since is None:
            away.append(each.id)
        elif _gap(each, now) >= CLEAR_SECONDS and not (quiet and settings.tell_when_over):
            end.append(Ending(each.id, each.away_since, say=settings.tell_when_over))
    return Changes(begin, tuple(seen), tuple(away), tuple(end), tuple(tell))


def _gap(held: Held, now: float) -> float:
    return 0.0 if held.away_since is None else now - held.away_since


def next_try(attempts: int, created_at: float, now: float) -> float | None:
    """When a message whose `attempts`th try just failed is tried again; None: given up."""
    wait = RETRY_SECONDS[min(attempts, len(RETRY_SECONDS)) - 1]
    return None if now + wait - created_at > GIVE_UP_SECONDS else now + wait


def checked_address(kind: ChannelKind, address: str) -> str:
    """`address` as kept, or ChannelRefused: an http or https address with a host and no user name in it;
    Discord's webhook addresses only for Discord; for ntfy a server and one topic."""
    address = address.strip()
    parts = _parts(address)
    path = [piece for piece in parts.path.split("/") if piece]
    if kind == "discord" and not (parts.scheme == "https" and parts.hostname in _DISCORD_HOSTS
                                  and len(path) >= 4 and path[:2] == ["api", "webhooks"]):
        raise ChannelRefused(ChannelRefusal.NOT_A_DISCORD_WEBHOOK, 422)
    if kind == "ntfy" and (not path or parts.query):
        raise ChannelRefused(ChannelRefusal.NOT_AN_NTFY_TOPIC, 422)
    return address


def _parts(address: str) -> SplitResult:
    invalid = ChannelRefused(ChannelRefusal.ADDRESS_INVALID, 422)
    if len(address) > ADDRESS_MAX or not address.isprintable() or " " in address:
        raise invalid
    try:
        parts = urlsplit(address)
        _ = parts.port
    except ValueError:
        raise invalid from None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None or parts.fragment:
        raise invalid
    return parts


def address_host(address: str) -> str:
    """All that is ever shown of an address: its host. The rest is the secret (a Discord webhook's token,
    an ntfy topic's name)."""
    return urlsplit(address).hostname or ""


__all__ = ["ADDRESS_MAX", "CHANNELS_MAX", "CLEAR_SECONDS", "GAP_SECONDS", "GIVE_UP_SECONDS", "LOOK_SECONDS",
           "RETRY_SECONDS", "Changes", "Ending", "address_host", "checked_address", "judge", "next_try"]
