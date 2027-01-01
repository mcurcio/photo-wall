"""Problems and their messages over PostgreSQL (decision 0050, central/infra/problem_store.py), on a test
clock, and the watch that drives them (central/infra/problem_watch.py).

Mutation probes: do not count time nobody looked -> the restart rows fail; send "over" where the first
message was refused -> the late-alarm row fails; keep a disabled channel's messages due -> its row fails."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from support.devices import seed_device

from central.db import ProcessTransactionClock
from central.infra import problem_store
from central.infra.problem_store import PROBLEMS_KEPT_SECONDS, PgProblems, ProblemRetention
from central.infra.problem_watch import ProblemWatch
from central.problems.model import (
    DEFAULT_SETTINGS,
    ChannelRefused,
    Finding,
    Look,
    Message,
    ProblemKey,
    ProblemLayer,
    Sent,
    Verdict,
)
from central.problems.ports import Due
from central.problems.views import ChannelAdd, ChannelChange
from central.scheduler import SchedulerFacts, SchedulerStatus

HOT = Finding(ProblemKey(ProblemLayer.NODE, "device-1", "", "too_hot"), "Node 28d0c1 is too hot", "Give it more air.")
ARRIVED, REFUSED, LOST = Sent("sent", True), Sent("status-404", False), Sent("no-answer", None)
SECRET = "https://discord.com/api/webhooks/123/secret-token"


class House:
    """The store over a database, with what it sees set by the test."""

    def __init__(self, registry, monkeypatch) -> None:
        self.db, self.clock = registry.db, registry.clock
        self.wrong, self.verdict, self.quiet = True, Verdict.CLEAR, False
        monkeypatch.setattr(problem_store, "fleet_look_in", lambda conn, scheduler, now: None)
        monkeypatch.setattr(problem_store, "problems_seen",
                            lambda *_: Look({HOT.key: HOT} if self.wrong else {}, lambda _: self.verdict))
        monkeypatch.setattr(problem_store, "_night_off_now_in", lambda conn, now: self.quiet)
        self.store = self.started()

    def started(self) -> PgProblems:
        """A Central that has just started."""
        return PgProblems(self.db, lambda: SchedulerFacts(SchedulerStatus.OK, {}, 0.0), console_url="https://wall.example/",
                          times=ProcessTransactionClock(self.clock))

    def minutes(self, count: int) -> None:
        for _ in range(count):
            self.store.look()
            self.clock.advance(60)

    def channel(self, name="Phone"):
        return next(each.id for each in self.store.add_channel(
            ChannelAdd(kind="discord", name=name, address=SECRET), by="console").channels if each.name == name)

    def send(self, *outcomes: Sent) -> list[str]:
        """Send what is due, each ending as given; what was sent."""
        due = self.store.due()
        assert len(due) == len(outcomes)
        for each, sent in zip(due, outcomes, strict=True):
            self.store.tried(each, sent)
        return [each.message.title for each in due]

    def rows(self, sql: str) -> list:
        with self.db.transaction() as conn:
            return conn.execute(sql).fetchall()


@pytest.fixture
def house(registry, monkeypatch) -> House:
    return House(registry, monkeypatch)


def test_a_lasting_problem_is_told_once_and_again_when_it_is_over(house):
    house.channel()
    house.minutes(15)
    assert house.store.due() == []
    house.minutes(1)
    [due] = house.store.due()
    assert (due.address, due.message.title, due.message.link) == (SECRET, HOT.title, "https://wall.example/#/hardware/device-1")
    house.store.tried(due, ARRIVED)
    house.minutes(60)
    assert house.store.due() == [] and house.store.next_due_in() is None
    house.wrong = False
    house.minutes(31)
    assert house.send(ARRIVED) == [f"Over: {HOT.title}"]
    [problem] = house.store.view().problems
    assert problem.ended_at is not None and problem.told_at is not None and not problem.clear


def test_a_look_that_changes_nothing_writes_nothing(house):
    house.channel()
    house.minutes(20)
    before = house.rows("SELECT xmin::text, * FROM problems")
    house.minutes(5)
    assert house.rows("SELECT xmin::text, * FROM problems") == before


def test_a_rename_reaches_an_open_problem_and_one_that_is_over(registry, house, monkeypatch):
    """Decision 0064. Mutation probes: serve `row["title"]`, or drop `_reworded_in` -> fails."""
    with registry.db.transaction() as conn:
        seed_device(conn, "device-1", "1000000028d0c1")
    house.minutes(2)
    registry.name_node("device-1", "Mantel", by="console")
    assert house.store.view().problems[0].title == "Node Mantel is too hot"
    renamed = replace(HOT, title="Node Mantel is too hot")
    monkeypatch.setattr(problem_store, "problems_seen",
                        lambda *_: Look({HOT.key: renamed} if house.wrong else {}, lambda _: house.verdict))
    house.minutes(1)
    assert [row["title"] for row in house.rows("SELECT title FROM problems")] == [renamed.title]
    house.wrong = False
    house.minutes(40)
    registry.name_node("device-1", "Sofa", by="console")
    [problem] = house.store.view().problems
    assert problem.ended_at is not None and problem.title == "Node Sofa is too hot"


def test_a_message_tried_again_after_a_rename_says_the_new_name(registry, house):
    """Mutation probe: send the queued title -> the old name."""
    with registry.db.transaction() as conn:
        seed_device(conn, "device-1", "1000000028d0c1")
    house.channel()
    house.minutes(16)
    assert house.send(LOST) == ["Node 28d0c1 is too hot"]
    registry.name_node("device-1", "Mantel", by="console")
    house.clock.advance(3600)
    assert house.send(ARRIVED) == ["Node Mantel is too hot"]


def test_with_no_channel_it_stays_untold_and_the_first_channel_hears_of_it(house):
    house.minutes(40)
    assert house.store.view().problems[0].told_at is None
    house.channel()
    house.minutes(1)
    assert house.send(ARRIVED) == [HOT.title]


def test_time_nobody_looked_never_counts(house):
    house.channel()
    house.minutes(10)
    house.clock.advance(1800)             # Central was down
    house.store = house.started()
    house.minutes(15)
    assert house.store.due() == []
    house.minutes(3)
    assert house.send(ARRIVED) == [HOT.title]
    house.wrong = False
    house.minutes(10)
    house.clock.advance(3600)             # looks failed for an hour
    house.minutes(30)
    assert house.store.due() == []        # the hour nobody looked did not end it
    house.minutes(3)
    assert house.send(ARRIVED) == [f"Over: {HOT.title}"]


def test_a_refused_message_is_tried_again_and_no_alarm_comes_late(house):
    house.channel("Works")
    house.channel("Refuses")
    house.minutes(16)
    due = house.store.due()
    first = {each.channel_id: each for each in due}
    names = {each.id: each.name for each in house.store.view().channels}
    for channel_id, each in first.items():
        house.store.tried(each, ARRIVED if names[channel_id] == "Works" else REFUSED)
    assert house.store.next_due_in() == 30
    assert {each.name: each.last_outcome for each in house.store.view().channels} == {"Works": "sent", "Refuses": "status-404"}
    house.wrong = False
    house.minutes(31)                     # over while the second channel never got through
    [over] = house.store.due()
    assert (names[over.channel_id], over.message.kind) == ("Works", "over")


@pytest.mark.parametrize("how", ["lost", "stopped"])
def test_a_message_that_may_have_arrived_is_followed_by_its_end(house, how):
    house.channel()
    house.minutes(16)
    [due] = house.store.due()
    if how == "lost":
        house.store.tried(due, LOST)      # else Central stopped while it sent
    house.wrong = False
    house.minutes(31)
    assert [each.message.kind for each in house.store.due()] == ["over"]


def test_a_message_central_stopped_in_the_middle_of_is_sent_again(house):
    house.channel()
    house.minutes(16)
    [first] = house.store.due()
    [again] = house.store.due()
    assert first.id == again.id


def test_a_message_is_given_up_after_a_day(house):
    house.channel()
    house.minutes(16)
    tries = 0
    while (wait := house.store.next_due_in()) is not None:
        house.clock.advance(wait)
        house.send(REFUSED)
        tries += 1
    assert 24 <= tries <= 30
    [message] = house.rows("SELECT given_up_at, sent_at, last_outcome FROM problem_messages")
    assert message["given_up_at"] is not None and message["sent_at"] is None and message["last_outcome"] == "status-404"


def test_quiet_is_the_houses_choice(house):
    house.channel()
    house.quiet = True
    house.minutes(60)
    assert house.store.due() == []
    house.store.save_settings(DEFAULT_SETTINGS.model_copy(update={"quiet_during_night_off": False}), by="console")
    house.minutes(1)
    assert house.send(ARRIVED) == [HOT.title]


def test_a_channel_turned_off_or_removed_is_sent_nothing_more(house):
    channel = house.channel()
    house.minutes(16)
    house.store.change_channel(channel, ChannelChange(name="Phone", enabled=False), by="console")
    assert house.store.due() == [] and house.store.next_due_in() is None
    house.store.remove_channel(channel)
    assert house.store.view().channels == () and house.rows("SELECT 1 FROM problem_messages") == []
    with pytest.raises(ChannelRefused):
        house.store.remove_channel(channel)


def test_no_view_carries_an_address_and_a_change_keeps_it(house):
    channel = house.channel()
    changed = house.store.change_channel(channel, ChannelChange(name="Study", enabled=True), by="console")
    assert (changed.channels[0].name, changed.channels[0].host) == ("Study", "discord.com")
    assert "secret-token" not in changed.model_dump_json()
    assert house.store.test_target(channel) == ("discord", SECRET)


def test_problems_that_ended_long_ago_are_cleared_with_their_messages(house):
    house.channel()
    house.minutes(16)
    house.verdict, house.wrong = Verdict.GONE, False
    house.minutes(1)
    with house.db.transaction() as conn:
        conn.execute("UPDATE problems SET ended_at = EXTRACT(EPOCH FROM now()) - %s", (PROBLEMS_KEPT_SECONDS - 60,))
    assert ProblemRetention(house.db.transaction).prune() == {"problems": 0}
    with house.db.transaction() as conn:
        conn.execute("UPDATE problems SET ended_at = ended_at - 120")
    assert ProblemRetention(house.db.transaction).prune() == {"problems": 1}
    assert house.rows("SELECT 1 FROM problem_messages") == []


def test_the_real_look_reads_a_fresh_house(registry):
    """No stand-in: every statement of the look runs, and a Central with no Node has only its own problems."""
    store = PgProblems(registry.db, lambda: SchedulerFacts(SchedulerStatus.STOPPED, {}, 0.0))
    store.look()
    assert "Central is not planning the show" in [problem.title for problem in store.view().problems]


class Sender:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, kind, address, message) -> Sent:
        self.sent.append(message.title)
        return ARRIVED


class Failing:
    """Problems whose first looks fail."""

    def __init__(self, failures: int) -> None:
        self.failures, self.looks = failures, 0

    def look(self) -> None:
        self.looks += 1
        if self.looks <= self.failures:
            raise RuntimeError("postgresql://user:word@host")

    def due(self):
        return []

    def tried(self, due, sent) -> None: ...

    def next_due_in(self):
        return None


def test_the_watch_goes_on_after_a_failed_look_and_says_so_without_its_message(caplog, monkeypatch):
    async def quick(_seconds: float, real=asyncio.sleep) -> None:
        await real(0)
    monkeypatch.setattr("central.infra.problem_watch.asyncio.sleep", quick)

    async def scene():
        problems = Failing(2)
        watch = ProblemWatch(problems, Sender(), now=lambda: 7.0, look_seconds=0.0)
        assert watch.health()["status"] == "starting"
        task = asyncio.create_task(watch.run())
        async with asyncio.timeout(5):
            while problems.looks < 1:
                await asyncio.sleep(0)
            while watch.health()["status"] != "failing":
                await asyncio.sleep(0)
            while watch.health()["status"] != "ok":
                await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scene())
    assert caplog.text.count("the watch of problems failed (RuntimeError)") == 1 and "word" not in caplog.text


def test_one_message_at_a_time_is_claimed_for_each_channel_the_oldest_first(house):
    first, second = house.channel("One"), house.channel("Two")
    house.minutes(16)
    house.send(ARRIVED, ARRIVED)
    house.wrong = False
    house.minutes(31)
    with house.db.transaction() as conn:       # an older message of the first channel waits too
        conn.execute("UPDATE problem_messages SET next_try_at=1, sent_at=NULL WHERE kind='began' AND channel_id=%s", (first,))
    due = {each.channel_id: each.message.kind for each in house.store.due()}
    assert due == {first: "began", second: "over"}


def test_a_channel_that_does_not_answer_holds_up_no_other():
    dues = [Due(uuid4(), uuid4(), "webhook", address, Message("began", "t", "x", None)) for address in ("slow", "fast")]
    tried: list[str] = []

    class Two(Failing):
        def due(self):
            return dues

        def tried(self, due, sent) -> None:
            tried.append(due.address)

    class Slow:
        async def send(self, kind, address, message) -> Sent:
            while address == "slow" and tried != ["fast"]:
                await asyncio.sleep(0)
            return ARRIVED

    async def scene():
        async with asyncio.timeout(5):
            await ProblemWatch(Two(0), Slow())._send()
    asyncio.run(scene())
    assert tried == ["fast", "slow"]


def test_an_unknown_channel_is_refused(house):
    with pytest.raises(ChannelRefused) as refused:
        house.store.test_target(uuid4())
    assert (refused.value.code, refused.value.status) == ("unknown-channel", 404)
