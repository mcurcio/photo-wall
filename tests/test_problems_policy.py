"""When a problem begins, ends and is told (decision 0050, central/problems/policy.py), pure.

Mutation probes: end a told problem at a gap of GAP_SECONDS -> the hot day sends more than one message;
let NOT_KNOWN end one -> the outage row fails; tell an explained one -> its row fails; count the time
before a long gap -> the blip row fails."""
from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from central.problems.model import (
    DEFAULT_SETTINGS,
    ChannelRefused,
    Finding,
    Held,
    Look,
    ProblemKey,
    ProblemLayer,
    Verdict,
)
from central.problems.policy import (
    CLEAR_SECONDS,
    GAP_SECONDS,
    GIVE_UP_SECONDS,
    LOOK_SECONDS,
    address_host,
    checked_address,
    judge,
    next_try,
)

KEY = ProblemKey(ProblemLayer.NODE, "device-1", "", "too_hot")
HOT = Finding(KEY, "Node 28d0c1 is too hot", "Give it more air.")
MINUTE = 60.0


class Wall:
    """The kept problems, moved on as the store moves them."""

    def __init__(self, **settings) -> None:
        self.settings = DEFAULT_SETTINGS.model_copy(update=settings)
        self.held: dict[UUID, Held] = {}
        self.told: list[float] = []
        self.over: list[float] = []
        self.unsaid: list[float] = []

    def look(self, now: float, wrong: bool, verdict=Verdict.CLEAR, *, explained=False, quiet=False) -> None:
        look = Look({KEY: Finding(KEY, HOT.title, HOT.text, explained)} if wrong else {}, lambda _: verdict)
        changes = judge(tuple(self.held.values()), look, now, self.settings, quiet=quiet)
        for ending in changes.end:
            self.held.pop(ending.id)
            (self.over if ending.say else self.unsaid).append(ending.at)
        for finding in changes.begin:
            each = Held(uuid4(), finding.key, now, None, None)
            self.held[each.id] = each
        for ids, since in ((changes.away, now), (changes.seen, None)):
            for each in map(self.held.pop, ids):
                self.held[each.id] = Held(each.id, each.key, each.began_at, since, each.told_at)
        for problem_id, _ in changes.tell:
            each = self.held.pop(problem_id)
            self.held[each.id] = Held(each.id, each.key, each.began_at, each.away_since, now)
            self.told.append(now)

    def through(self, start: float, end: float, wrong: bool, verdict=Verdict.CLEAR, **kwargs) -> None:
        now = start
        while now < end:
            self.look(now, wrong, verdict, **kwargs)
            now += LOOK_SECONDS


def test_a_day_of_heat_with_healthy_gaps_is_one_message_and_one_when_it_is_over():
    """2026-12-30: hot 9:41-10:55 (with 10 s of health inside), 11:06-11:53, 12:10-15:08, 15:12-15:21,
    15:22-17:28, in minutes of the day."""
    wall = Wall()
    spells = [(581, 655), (666, 713), (730, 908), (912, 921), (922, 1048)]
    for minute in range(570, 1200):
        wall.look(minute * MINUTE, any(start <= minute < end for start, end in spells))
    assert wall.told == [(581 + 15) * MINUTE]
    assert wall.over == [1048 * MINUTE] and wall.unsaid == []


def test_what_heals_itself_is_never_told():
    wall = Wall()
    for spell in range(20):         # ten minutes wrong, five well, over and over
        wall.through(spell * 900, spell * 900 + 600, True)
        wall.through(spell * 900 + 600, spell * 900 + 900, False)
    assert wall.told == [] and len(wall.unsaid) == 20


def test_a_moment_of_health_does_not_start_the_clock_again():
    wall = Wall()
    wall.through(0, 8 * MINUTE, True)
    wall.look(8 * MINUTE, False)
    wall.through(9 * MINUTE, 20 * MINUTE, True)
    assert wall.told == [15 * MINUTE]


@pytest.mark.parametrize("verdict", [Verdict.CLEAR, Verdict.NOT_KNOWN])
def test_before_it_is_told_a_long_gap_starts_the_clock_again(verdict):
    wall = Wall()
    wall.look(0, True)
    wall.through(MINUTE, 20 * MINUTE, False, verdict)
    wall.through(20 * MINUTE, 34 * MINUTE, True)
    assert wall.told == []
    wall.through(34 * MINUTE, 37 * MINUTE, True)
    assert wall.told == [35 * MINUTE]


def test_not_knowing_never_ends_what_was_told_and_never_counts_towards_its_end():
    wall = Wall()
    wall.through(0, 16 * MINUTE, True)
    wall.through(16 * MINUTE, 300 * MINUTE, False, Verdict.NOT_KNOWN)
    assert wall.over == [] and len(wall.held) == 1
    wall.through(300 * MINUTE, 320 * MINUTE, False)
    wall.look(320 * MINUTE, False, Verdict.NOT_KNOWN)
    wall.through(321 * MINUTE, 321 * MINUTE + CLEAR_SECONDS, False)
    assert wall.over == []
    wall.look(321 * MINUTE + CLEAR_SECONDS, False)
    assert wall.over == [321 * MINUTE] and len(wall.told) == 1


def test_what_is_gone_ends_without_a_word():
    wall = Wall()
    wall.through(0, 16 * MINUTE, True)
    wall.look(16 * MINUTE, False, Verdict.GONE)
    assert (wall.over, wall.unsaid, wall.held) == ([], [16 * MINUTE], {})


def test_what_another_problem_explains_is_timed_and_told_once_nothing_does():
    wall = Wall()
    wall.through(0, 40 * MINUTE, True, explained=True)
    assert wall.told == []
    wall.look(40 * MINUTE, True)
    assert wall.told == [40 * MINUTE]


def test_quiet_time_holds_both_messages():
    wall = Wall()
    wall.through(0, 60 * MINUTE, True, quiet=True)
    assert wall.told == []
    wall.look(60 * MINUTE, True)
    assert wall.told == [60 * MINUTE]
    wall.through(61 * MINUTE, 120 * MINUTE, False, quiet=True)
    assert wall.over == []
    wall.look(120 * MINUTE, False)
    assert wall.over == [61 * MINUTE]


def test_the_settings_choose_how_long_and_whether_over_is_said():
    wall = Wall(tell_after_minutes=5, tell_when_over=False)
    wall.through(0, 6 * MINUTE, True)
    assert wall.told == [5 * MINUTE]
    wall.through(6 * MINUTE, 40 * MINUTE, False, quiet=True)
    assert wall.over == [] and wall.unsaid == [6 * MINUTE]


def test_a_look_that_finds_nothing_new_changes_nothing():
    held = Held(uuid4(), KEY, 0, None, 900)
    assert not any(vars_of(judge([held], Look({KEY: HOT}, lambda _: Verdict.CLEAR), 5000, DEFAULT_SETTINGS, quiet=False)))
    assert not any(vars_of(judge([], Look({}, lambda _: Verdict.CLEAR), 0, DEFAULT_SETTINGS, quiet=False)))


def vars_of(changes) -> list:
    return [changes.begin, changes.seen, changes.away, changes.end, changes.tell]


def test_a_failed_message_is_tried_less_and_less_often_for_a_day():
    now, tries = 0.0, 0
    waits = []
    while True:
        tries += 1
        again = next_try(tries, 0.0, now)
        if again is None:
            break
        waits.append(again - now)
        now = again
    assert waits[:5] == [30, 120, 600, 3600, 3600] and set(waits[4:]) == {3600}
    assert GIVE_UP_SECONDS - 3600 < now <= GIVE_UP_SECONDS
    assert GAP_SECONDS < CLEAR_SECONDS


DISCORD = "https://discord.com/api/webhooks/123/token"


@pytest.mark.parametrize(("kind", "address"), [
    ("discord", DISCORD), ("ntfy", "https://ntfy.sh/a-topic"), ("ntfy", "http://ntfy.example:8080/base/topic"),
    ("webhook", "http://homeassistant.example:8123/api/webhook/some-id"), ("webhook", "https://example.org/hook?key=1")])
def test_addresses_that_are_kept(kind, address):
    assert checked_address(kind, f" {address} ") == address


@pytest.mark.parametrize(("kind", "address", "code"), [
    ("discord", "https://example.org/api/webhooks/1/t", "not-a-discord-webhook"),
    ("discord", DISCORD.replace("https", "http"), "not-a-discord-webhook"),
    ("discord", "https://discord.com.example.org/api/webhooks/1/t", "not-a-discord-webhook"),
    ("discord", "https://discord.com/channels/1/2", "not-a-discord-webhook"),
    ("ntfy", "https://ntfy.sh", "not-an-ntfy-topic"), ("webhook", "ftp://example.org/x", "address-invalid"),
    ("webhook", "https://user:word@example.org/x", "address-invalid"), ("webhook", "https:///x", "address-invalid"),
    ("webhook", "https://example.org/a b", "address-invalid"), ("webhook", "https://example.org:port/", "address-invalid"),
    ("webhook", "https://example.org/" + "x" * 2048, "address-invalid")])
def test_addresses_that_are_refused(kind, address, code):
    with pytest.raises(ChannelRefused) as refused:
        checked_address(kind, address)
    assert refused.value.code == code


def test_only_the_host_of_an_address_is_ever_shown():
    assert address_host(DISCORD) == "discord.com" and address_host("https://ntfy.sh/secret-topic") == "ntfy.sh"
