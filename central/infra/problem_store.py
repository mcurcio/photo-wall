"""Problems and who is told, over PostgreSQL (decision 0050, migration 150): the one repository of
`problems`, `notification_channels`, `problem_messages` and `singletons` 'notifications'.

- Every time is the database's clock's, the one the facts judged here are stamped by.
- A look is read from one read-only snapshot, then judged and kept in one short transaction, with the
  messages it calls for (a transactional outbox). A look that changes nothing writes nothing (0033).
- `resume` is how time nobody watched is not counted: at the first look of a process, and after looks
  failed for longer than a gap, an untold problem's clock starts again and a told one's ending does.
- A channel's address leaves this module only for the sender (`due`, `test_target`).

One Central runs at a time (decision 0033's one scheduler), so a message is claimed by counting its try, not by a
lease: if this process stops while it sends, the try's result is not known (`may_have_arrived`), and the
message is due again.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any, Final
from uuid import UUID, uuid4

from central.actor import Actor
from central.db import Database, DatabaseTransactionClock, TransactionClock
from central.fleet.fleet_look import fleet_look_in
from central.fleet.node_names import node_names_in
from central.fleet.problem_words import title_now
from central.fleet.problems_seen import FrameSeen, problems_seen
from central.frame_status.model import ProblemCode, Row, StatusWord
from central.infra.batched_retention import Begin, drain
from central.infra.house_store import house_time_in
from central.infra.power_store import power_policy_in
from central.infra.singletons import Singleton
from central.problems.model import (
    DEFAULT_SETTINGS,
    ChannelKind,
    ChannelRefusal,
    ChannelRefused,
    Finding,
    Held,
    Message,
    MessageKind,
    NotificationSettings,
    ProblemKey,
    ProblemLayer,
    Sent,
)
from central.problems.policy import (
    CHANNELS_MAX,
    GAP_SECONDS,
    LOOK_SECONDS,
    Ending,
    address_host,
    checked_address,
    judge,
    next_try,
)
from central.problems.ports import Due
from central.problems.views import (
    ChannelAdd,
    ChannelChange,
    ChannelView,
    NotificationsView,
    ProblemView,
)
from central.scheduler import SchedulerFacts
from rules.house_time import window_at
from rules.power_timetable import night_off_in_force

PROBLEMS_KEPT_SECONDS: Final = 90 * 86400.0
PROBLEMS_SHOWN: Final = 50           # the ended ones the page shows, newest first
_BY: Final[Actor] = "central"
_SETTINGS: Final[Singleton[NotificationSettings]] = Singleton("notifications", NotificationSettings)
_FRAMES_SQL: Final = ("SELECT f.id, f.name, f.device_id, f.output_id, s.word, s.because, s.problem "
                      "FROM frames f JOIN frame_status s ON s.frame_id = f.id")


class PgProblems:
    """central.problems.ports `Problems` and `Notifications`."""

    def __init__(self, db: Database, scheduler: Callable[[], SchedulerFacts], *, console_url: str | None = None,
                 times: TransactionClock = DatabaseTransactionClock()) -> None:
        """`scheduler`: how Central's scheduler stands now (central/app.py). `console_url`: where a person
        opens the console (None: messages carry no link). `times`: a test's clock."""
        self._db, self._scheduler, self._times = db, scheduler, times
        self._console = None if not console_url else console_url.rstrip("/")
        self._looked_at: float | None = None

    # --- The watch ------------------------------------------------------------------------------------

    def look(self) -> None:
        scheduler = self._scheduler()
        with self._db.read_snapshot() as conn:
            now = self._times.now_in(conn)
            look = problems_seen(fleet_look_in(conn, scheduler, now=now), _frames_in(conn), scheduler)
            quiet = _night_off_now_in(conn, now)
        with self._db.transaction() as conn:
            if self._looked_at is None or now - self._looked_at > LOOK_SECONDS + GAP_SECONDS:
                _resume_in(conn, now)
            settings = _settings_in(conn)
            changes = judge(_held_in(conn), look, now, settings, quiet=settings.quiet_during_night_off and quiet)
            for ending in changes.end:
                self._end_in(conn, ending, now)
            for finding in changes.begin:
                _begin_in(conn, finding, now)
            _reworded_in(conn, look.wrong.values(), now)
            _away_in(conn, changes.away, now, now)
            _away_in(conn, changes.seen, None, now)
            for problem_id, finding in changes.tell:
                self._tell_in(conn, problem_id, finding, now)
        self._looked_at = now

    def _tell_in(self, conn: Any, problem_id: UUID, finding: Finding, now: float) -> None:
        """Queue the first message on every channel that is on, and mark the problem told if there is one:
        with none it stays untold, so the first channel added hears of it."""
        channels = [row["id"] for row in conn.execute("SELECT id FROM notification_channels WHERE enabled ORDER BY id")]
        for channel_id in channels:
            _queue_in(conn, problem_id, channel_id, Message("began", finding.title, finding.text, self._link(finding.key)), now)
        if channels:
            conn.execute("UPDATE problems SET told_at=%(now)s, title=%(title)s, text=%(text)s, changed_at=%(now)s, changed_by=%(by)s "
                         "WHERE id=%(id)s", {"now": now, "title": finding.title, "text": finding.text, "by": _BY, "id": problem_id})

    def _end_in(self, conn: Any, ending: Ending, now: float) -> None:
        """Close it. A first message still waiting is given up (no late alarm); a channel whose first message
        arrived, or may have, hears that it is over."""
        row = conn.execute("UPDATE problems SET ended_at=%(at)s, changed_at=%(now)s, changed_by=%(by)s WHERE id=%(id)s "
                           "RETURNING layer, subject, part, code, title",
                           {"at": ending.at, "now": now, "by": _BY, "id": ending.id}).fetchone()
        heard = conn.execute("SELECT m.channel_id FROM problem_messages m JOIN notification_channels c ON c.id = m.channel_id "
                             "WHERE m.problem_id=%s AND m.kind='began' AND c.enabled AND (m.sent_at IS NOT NULL OR m.may_have_arrived) "
                             "ORDER BY m.channel_id", (ending.id,)).fetchall()
        _give_up_in(conn, "problem_id=%(id)s", {"id": ending.id}, "over-first", now)
        for told in heard if ending.say else ():
            _queue_in(conn, ending.id, told["channel_id"], Message(
                "over", _over(_titles_in(conn)(row)), "It is no longer so.", self._link(_key(row))), now)

    def due(self) -> Sequence[Due]:
        """What is sent next, in the words and by the names of now: it may have waited through a rename."""
        with self._db.transaction() as conn:
            now = self._times.now_in(conn)
            rows = conn.execute(
                "UPDATE problem_messages m SET attempts=attempts+1, may_have_arrived=TRUE, changed_at=%(now)s, changed_by=%(by)s "
                "FROM notification_channels c, problems p WHERE c.id = m.channel_id AND p.id = m.problem_id AND m.id IN ("
                "SELECT DISTINCT ON (channel_id) id FROM problem_messages WHERE next_try_at <= %(now)s "
                "ORDER BY channel_id, created_at, id) "
                "RETURNING m.id, m.channel_id, m.kind AS message_kind, m.text AS message_text, m.link, c.kind, c.address, "
                "p.layer, p.subject, p.code, p.title, p.text",
                {"now": now, "by": _BY}).fetchall()
            title_of = _titles_in(conn) if rows else str
        return [Due(row["id"], row["channel_id"], row["kind"], row["address"], (
                    Message("over", _over(title_of(row)), row["message_text"], row["link"]) if row["message_kind"] == "over"
                    else Message("began", title_of(row), row["text"], row["link"]))) for row in rows]

    def tried(self, due: Due, sent: Sent) -> None:
        with self._db.transaction() as conn:
            now = self._times.now_in(conn)
            _outcome_in(conn, due.channel_id, sent, now)
            row = conn.execute("SELECT attempts, created_at, may_have_arrived FROM problem_messages "
                               "WHERE id=%s AND next_try_at IS NOT NULL FOR UPDATE", (due.id,)).fetchone()
            if row is None:           # given up while it was being sent: over, or its channel turned off
                return
            again = None if sent.delivered else next_try(row["attempts"], row["created_at"], now)
            conn.execute(
                "UPDATE problem_messages SET next_try_at=%(again)s, sent_at=%(sent)s, given_up_at=%(given_up)s, "
                "may_have_arrived=%(may)s, last_outcome=%(outcome)s, changed_at=%(now)s, changed_by=%(by)s WHERE id=%(id)s",
                {"again": again, "sent": now if sent.delivered else None, "now": now, "by": _BY, "id": due.id,
                 "given_up": now if again is None and not sent.delivered else None, "may": sent.delivered is not False,
                 "outcome": sent.outcome})

    def next_due_in(self) -> float | None:
        with self._db.transaction() as conn:
            now = self._times.now_in(conn)
            at = conn.execute("SELECT min(next_try_at) AS at FROM problem_messages WHERE next_try_at IS NOT NULL").fetchone()["at"]
        return None if at is None else max(0.0, at - now)

    def _link(self, key: ProblemKey) -> str | None:
        if self._console is None:
            return None
        if key.layer is ProblemLayer.FRAME:
            return f"{self._console}/#/wall/frames/{key.subject}/overview"
        return f"{self._console}/#/hardware" + ("" if key.layer is ProblemLayer.CENTRAL else f"/{key.subject}")

    # --- Settings › Notifications -----------------------------------------------------------------------

    def view(self) -> NotificationsView:
        with self._db.read_snapshot() as conn:
            return _view_in(conn)

    def save_settings(self, settings: NotificationSettings, *, by: Actor) -> NotificationsView:
        with self._db.transaction() as conn:
            _SETTINGS.write_in(conn, settings, by=by, times=self._times)
            return _view_in(conn)

    def add_channel(self, add: ChannelAdd, *, by: Actor) -> NotificationsView:
        address = checked_address(add.kind, add.address)
        with self._db.transaction() as conn:
            if conn.execute("SELECT count(*) AS n FROM notification_channels").fetchone()["n"] >= CHANNELS_MAX:
                raise ChannelRefused(ChannelRefusal.TOO_MANY_CHANNELS, 409)
            now = self._times.now_in(conn)
            conn.execute("INSERT INTO notification_channels (id, kind, name, address, enabled, created_at, created_by, "
                         "changed_at, changed_by) VALUES (%(id)s, %(kind)s, %(name)s, %(address)s, TRUE, %(now)s, %(by)s, %(now)s, %(by)s)",
                         {"id": uuid4(), "kind": add.kind, "name": add.name, "address": address, "now": now, "by": by})
            return _view_in(conn)

    def change_channel(self, channel_id: UUID, change: ChannelChange, *, by: Actor) -> NotificationsView:
        """A channel turned off gives up what waits for it."""
        with self._db.transaction() as conn:
            _channel_in(conn, channel_id)
            now = self._times.now_in(conn)
            conn.execute(
                "UPDATE notification_channels SET name=%(name)s, enabled=%(enabled)s, changed_at=%(now)s, changed_by=%(by)s WHERE id=%(id)s",
                {"name": change.name, "enabled": change.enabled, "now": now, "by": by, "id": channel_id})
            if not change.enabled:
                _give_up_in(conn, "channel_id=%(id)s", {"id": channel_id}, "channel-off", now)
            return _view_in(conn)

    def remove_channel(self, channel_id: UUID) -> NotificationsView:
        with self._db.transaction() as conn:
            _channel_in(conn, channel_id)
            conn.execute("DELETE FROM notification_channels WHERE id=%s", (channel_id,))
            return _view_in(conn)

    def test_target(self, channel_id: UUID) -> tuple[ChannelKind, str]:
        with self._db.transaction() as conn:
            row = _channel_in(conn, channel_id)
        return row["kind"], row["address"]

    def tested(self, channel_id: UUID, sent: Sent) -> float:
        with self._db.transaction() as conn:
            now = self._times.now_in(conn)
            _outcome_in(conn, channel_id, sent, now)
        return now


class ProblemRetention:
    """Problems that ended over PROBLEMS_KEPT_SECONDS ago, with their messages: the scheduler's
    "problem-retention" step, in bounded batches (central/infra/batched_retention.py)."""

    def __init__(self, begin: Begin, *, batch_rows: int = 100, batches: int = 4) -> None:
        self._begin, self._batch_rows, self._batches = begin, batch_rows, batches

    def prune(self) -> dict[str, int]:
        return {"problems": drain(
            self._begin, "WITH due AS (SELECT id FROM problems WHERE ended_at < "
            f"EXTRACT(EPOCH FROM clock_timestamp()) - {PROBLEMS_KEPT_SECONDS} ORDER BY ended_at LIMIT %(batch_rows)s) "
            "DELETE FROM problems p USING due WHERE p.id = due.id", {}, batch_rows=self._batch_rows, batches=self._batches)}


def _settings_in(conn: Any) -> NotificationSettings:
    stored = _SETTINGS.read_in(conn)
    return DEFAULT_SETTINGS if stored is None else stored.value


def _night_off_now_in(conn: Any, now: float) -> bool:
    """Whether the house's Night off is on now, whichever Frames follow it: quiet is the house's."""
    night_off = night_off_in_force(power_policy_in(conn, now))
    return night_off is not None and bool(night_off.days) and window_at(night_off.when, house_time_in(conn), now) is not None


def _frames_in(conn: Any) -> list[FrameSeen]:
    return [FrameSeen(row["id"], row["name"], None if row["word"] is None else StatusWord(row["word"]), Row(row["because"]),
                      None if row["problem"] is None else ProblemCode(row["problem"]), row["device_id"], row["output_id"])
            for row in conn.execute(_FRAMES_SQL).fetchall()]


def _key(row: Any) -> ProblemKey:
    return ProblemKey(ProblemLayer(row["layer"]), row["subject"], row["part"], row["code"])


def _held_in(conn: Any) -> list[Held]:
    return [Held(row["id"], _key(row), row["began_at"], row["away_since"], row["told_at"]) for row in conn.execute(
        "SELECT id, layer, subject, part, code, began_at, away_since, told_at FROM problems WHERE ended_at IS NULL "
        "ORDER BY began_at, id FOR UPDATE").fetchall()]


def _resume_in(conn: Any, now: float) -> None:
    """Nobody looked for a while: what was not told ends unsaid, and no ending counts that time."""
    conn.execute("UPDATE problems SET ended_at=%(now)s, changed_at=%(now)s, changed_by=%(by)s WHERE ended_at IS NULL AND told_at IS NULL",
                 {"now": now, "by": _BY})
    conn.execute("UPDATE problems SET away_since=NULL, changed_at=%(now)s, changed_by=%(by)s WHERE ended_at IS NULL AND away_since IS NOT NULL",
                 {"now": now, "by": _BY})


def _begin_in(conn: Any, finding: Finding, now: float) -> None:
    key = finding.key
    conn.execute("INSERT INTO problems (id, layer, subject, part, code, title, text, began_at, created_at, created_by, changed_at, changed_by) "
                 "VALUES (%(id)s, %(layer)s, %(subject)s, %(part)s, %(code)s, %(title)s, %(text)s, %(now)s, %(now)s, %(by)s, %(now)s, %(by)s)",
                 {"id": uuid4(), "layer": key.layer.value, "subject": key.subject, "part": key.part, "code": key.code,
                  "title": finding.title, "text": finding.text, "now": now, "by": _BY})


def _over(title: str) -> str:
    return f"Over: {title}"


def _reworded_in(conn: Any, findings: Iterable[Finding], now: float) -> None:
    """Keep the words of an open problem as they are now: it may name something renamed since."""
    rows = [(each.key.layer.value, each.key.subject, each.key.part, each.key.code, each.title, each.text) for each in findings]
    if rows:
        conn.execute(
            "UPDATE problems p SET title=n.title, text=n.text, changed_at=%s, changed_by=%s "
            "FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[]) AS n(layer, subject, part, code, title, text) "
            "WHERE p.ended_at IS NULL AND (p.layer, p.subject, p.part, p.code) = (n.layer, n.subject, n.part, n.code) "
            "AND (p.title, p.text) IS DISTINCT FROM (n.title, n.text)", (now, _BY, *(list(column) for column in zip(*rows, strict=True))))


def _titles_in(conn: Any) -> Callable[[Any], str]:
    """A kept problem's title (a row with its key and `title`) by the names of now: a rename reaches what ended
    before it. One whose Node or Frame is gone keeps its words."""
    frames = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM frames").fetchall()}
    nodes = {device_id: name.called for device_id, name in node_names_in(conn).items()}

    def title(row: Any) -> str:
        name = (frames if row["layer"] == ProblemLayer.FRAME else nodes).get(row["subject"])
        kept: str = row["title"]
        return kept if name is None else title_now(kept, row["layer"], row["code"], name, frames.values())
    return title


def _away_in(conn: Any, ids: Iterable[UUID], since: float | None, now: float) -> None:
    ids = list(ids)
    if ids:
        conn.execute("UPDATE problems SET away_since=%s, changed_at=%s, changed_by=%s WHERE id = ANY(%s)", (since, now, _BY, ids))


def _queue_in(conn: Any, problem_id: UUID, channel_id: UUID, message: Message, now: float) -> None:
    kind: MessageKind = message.kind
    conn.execute("INSERT INTO problem_messages (id, problem_id, channel_id, kind, title, text, link, next_try_at, created_at, created_by, "
                 "changed_at, changed_by) VALUES (%(id)s, %(problem)s, %(channel)s, %(kind)s, %(title)s, %(text)s, %(link)s, %(now)s, "
                 "%(now)s, %(by)s, %(now)s, %(by)s)",
                 {"id": uuid4(), "problem": problem_id, "channel": channel_id, "kind": kind, "title": message.title,
                  "text": message.text, "link": message.link, "now": now, "by": _BY})


def _give_up_in(conn: Any, where: str, params: dict[str, Any], outcome: str, now: float) -> None:
    conn.execute(f"UPDATE problem_messages SET next_try_at=NULL, given_up_at=%(now)s, last_outcome=%(outcome)s, changed_at=%(now)s, "
                 f"changed_by=%(by)s WHERE {where} AND next_try_at IS NOT NULL", {**params, "now": now, "outcome": outcome, "by": _BY})


def _outcome_in(conn: Any, channel_id: UUID, sent: Sent, now: float) -> None:
    conn.execute("UPDATE notification_channels SET last_tried_at=%s, last_outcome=%s WHERE id=%s", (now, sent.outcome, channel_id))


def _channel_in(conn: Any, channel_id: UUID) -> Any:
    row = conn.execute("SELECT id, kind, address FROM notification_channels WHERE id=%s FOR UPDATE", (channel_id,)).fetchone()
    if row is None:
        raise ChannelRefused(ChannelRefusal.UNKNOWN_CHANNEL, 404)
    return row


def open_problems_in(conn: Any) -> tuple[dict[str, int], int]:
    """How many problems are not over, by layer, and how many messages wait to be sent, in the caller's
    transaction (central/infra/metrics.py)."""
    layers = conn.execute("SELECT layer, count(*) AS n FROM problems WHERE ended_at IS NULL GROUP BY layer ORDER BY layer").fetchall()
    waiting = conn.execute("SELECT count(*) AS n FROM problem_messages WHERE next_try_at IS NOT NULL").fetchone()["n"]
    return {row["layer"]: row["n"] for row in layers}, waiting


def _view_in(conn: Any) -> NotificationsView:
    channels = conn.execute("SELECT id, kind, name, address, enabled, last_tried_at, last_outcome FROM notification_channels "
                            "ORDER BY created_at, id").fetchall()
    title_of = _titles_in(conn)
    columns = "id, layer, subject, part, code, title, text, began_at, ended_at, told_at, away_since"
    problems = [*conn.execute(f"SELECT {columns} FROM problems WHERE ended_at IS NULL ORDER BY began_at DESC, id").fetchall(),
                *conn.execute(f"SELECT {columns} FROM problems WHERE ended_at IS NOT NULL ORDER BY ended_at DESC, id LIMIT %s",
                              (PROBLEMS_SHOWN,)).fetchall()]
    return NotificationsView(
        settings=_settings_in(conn),
        channels=tuple(ChannelView(id=row["id"], kind=row["kind"], name=row["name"], host=address_host(row["address"]),
                                   enabled=row["enabled"], last_tried_at=row["last_tried_at"], last_outcome=row["last_outcome"])
                       for row in channels),
        problems=tuple(ProblemView(id=row["id"], layer=ProblemLayer(row["layer"]), subject=row["subject"], part=row["part"],
                                   title=title_of(row), text=row["text"], began_at=row["began_at"], ended_at=row["ended_at"],
                                   told_at=row["told_at"], clear=row["ended_at"] is None and row["away_since"] is not None)
                       for row in problems))


__all__ = ["PROBLEMS_KEPT_SECONDS", "PROBLEMS_SHOWN", "PgProblems", "ProblemRetention", "open_problems_in"]
