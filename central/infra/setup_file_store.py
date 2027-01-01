"""The setup files over PostgreSQL (decision 0066 §6; migration 175): the one writer of `setup_file_uses`
and of the `singletons` document 'setup_file_found'.

`PgSetupFiles` reads in the caller's transaction: the file in use, the one a tool opened with, and what the
console says of them; the media worker's look keeps what it found through it. `PgSetupSteps` is a person's
"Use the new steps" and "Go back". Which entries of a file can be used is central/frame_setup/newer.py's.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Final

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from central.actor import Actor
from central.db import Database, DatabaseTransactionClock
from central.displays.ports import DisplayRefused
from central.frame_setup.newer import Document, Used, says_the_same, used
from central.frame_setup.setup_file import SetupFile
from central.frame_setup.views import NewStepsView, SetupRefusal, StepsView
from central.infra.singletons import Singleton
from central.infra.transactions import pg_connection
from central.kernel.transactions import Transaction

_CLOCK: Final = DatabaseTransactionClock()
_STANDING: Final = "SELECT use_id, number, at FROM setup_file_uses WHERE withdrawn_at IS NULL ORDER BY use_id DESC LIMIT 1"
_KEPT: Final = 8                        # read files held in memory: the one in use, the one found, an open tool's


class _FoundDocument(BaseModel):
    """The newest file the look read, whole and as written, and the ETag it came with."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    etag: str | None
    file: dict[str, Any]


FOUND: Final[Singleton[_FoundDocument]] = Singleton("setup_file_found", _FoundDocument)


class PgSetupFiles:
    """`built_in`: the file this version of Central ships. A file read once is kept in memory: the open page
    asks each second."""

    def __init__(self, built_in: SetupFile) -> None:
        self._built_in = built_in
        self._read: dict[tuple[str, int], Used] = {}

    # ---- a person's, for every Frame ----

    def in_use_in(self, conn: Any) -> SetupFile:
        row = self._taken_in(conn)
        return self._built_in if row is None else self._use_in(conn, row)

    def numbered_in(self, conn: Any, number: int | None) -> SetupFile:
        """The file an open tool began with; the built-in one where that number was never taken, and the one in
        use for None."""
        if number is None:
            return self.in_use_in(conn)
        row = None if number <= self._built_in.number else conn.execute(
            "SELECT use_id, number, at FROM setup_file_uses WHERE number=%s ORDER BY use_id DESC LIMIT 1", (number,)).fetchone()
        return self._built_in if row is None else self._use_in(conn, row)

    def view_in(self, conn: Any) -> StepsView:
        taken = self._taken_in(conn)
        now = self._built_in if taken is None else self._use_in(conn, taken)
        found, newer = FOUND.read_in(conn), None
        if found is not None and found.value.file["number"] > now.number:
            read = self._used(("found", found.revision), lambda: found.value.file)
            if not says_the_same(now, read.file):
                newer = NewStepsView(number=read.file.number, news=read.file.news, partly=bool(read.passed_over))
        return StepsView(number=now.number, since=None if taken is None else float(taken["at"]), newer=newer)

    def _taken_in(self, conn: Any) -> Mapping[str, Any] | None:
        """The newest standing use, where it is above the built-in file."""
        row = conn.execute(_STANDING).fetchone()
        return None if row is None or row["number"] <= self._built_in.number else row

    def _use_in(self, conn: Any, row: Mapping[str, Any]) -> SetupFile:
        return self._used(("use", row["use_id"]), lambda: conn.execute(
            "SELECT document FROM setup_file_uses WHERE use_id=%s", (row["use_id"],)).fetchone()["document"]).file

    def _used(self, key: tuple[str, int], document: Callable[[], Document]) -> Used:
        held = self._read.get(key)
        if held is None:
            held = used(self._built_in, document())
            self._read = {**dict(list(self._read.items())[1 - _KEPT:]), key: held}
        return held

    # ---- the media worker's look (central/frame_setup/sync.py `FoundSetupFile`) ----

    def etag_within(self, tx: Transaction) -> str | None:
        found = FOUND.read_in(pg_connection(tx))
        return None if found is None else found.value.etag

    def found_within(self, tx: Transaction, document: Document, *, etag: str | None) -> None:
        FOUND.write_in(pg_connection(tx), _FoundDocument(etag=etag, file=dict(document)), by="central", times=_CLOCK)


class PgSetupSteps:
    """What a person presses. DisplayRefused: steps_changed 409 when the file shown is not the one it is now."""

    def __init__(self, db: Database, files: PgSetupFiles) -> None:
        self._db = db
        self._files = files

    def use(self, number: int, *, by: Actor) -> StepsView:
        """Use the file that was found, from now on and at every Frame; pressed twice, once."""
        with self._db.transaction() as conn:
            conn.execute("LOCK TABLE setup_file_uses IN SHARE ROW EXCLUSIVE MODE")
            stands = self._files.view_in(conn)
            if stands.number != number:
                found = FOUND.read_in(conn)
                if (stands.newer is None or stands.newer.number != number or found is None
                        or found.value.file["number"] != number):           # another was found, perhaps just now
                    raise DisplayRefused(SetupRefusal.STEPS_CHANGED, 409)
                conn.execute("INSERT INTO setup_file_uses (number, document, at, created_by) VALUES (%s, %s, %s, %s)",
                             (number, Jsonb(found.value.file), _CLOCK.now_in(conn), by))
            return self._files.view_in(conn)

    def go_back(self, number: int, *, by: Actor) -> StepsView:
        """Undo the newest "Use the new steps": the file used before it, or the built-in one."""
        with self._db.transaction() as conn:
            conn.execute("LOCK TABLE setup_file_uses IN SHARE ROW EXCLUSIVE MODE")
            stands = self._files.view_in(conn)
            if stands.number != number or stands.since is None:
                raise DisplayRefused(SetupRefusal.STEPS_CHANGED, 409)
            conn.execute("UPDATE setup_file_uses SET withdrawn_at=%s, withdrawn_by=%s WHERE use_id=(SELECT max(use_id) "
                         "FROM setup_file_uses WHERE withdrawn_at IS NULL)", (_CLOCK.now_in(conn), by))
            return self._files.view_in(conn)


__all__ = ["PgSetupFiles", "PgSetupSteps"]
