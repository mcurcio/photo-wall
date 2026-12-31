"""The SQL a test's code runs through psycopg connections, as it is sent: what a read costs in
statements, never how it is written."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from unittest import mock

import psycopg


@contextmanager
def statements() -> Iterator[list[str]]:
    """Every statement any connection executes inside the block, in order."""
    log: list[str] = []
    execute = psycopg.Connection.execute

    def logged(self, query, *args, **kwargs):
        log.append(query if isinstance(query, str) else str(query))
        return execute(self, query, *args, **kwargs)

    with mock.patch.object(psycopg.Connection, "execute", logged):
        yield log
