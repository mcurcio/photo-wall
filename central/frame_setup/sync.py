"""`SyncSetupFileHandler`: look on the default branch for a newer setup file (decision 0066 §6) and keep it,
whole and as written, for a person to take. What cannot be read as a setup file is logged and left: the one
found before stays. A failure of the origin is the job's own, and the next look is its retry.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Final, Protocol, TypeVar

from central.frame_setup.newer import (
    MAX_FILE_BYTES,
    Document,
    NotASetupFile,
    document_of,
)
from central.kernel.job_types import SyncSetupFile
from central.kernel.ports import RepositoryFiles
from central.kernel.transactions import Transaction, Transactions
from contracts.time import Clock

LOG = logging.getLogger("central.frame_setup.sync")
SETUP_FILE: Final = "central/frame_setup/setup.json"     # in the repository, as in Central
T = TypeVar("T")


class FoundSetupFile(Protocol):
    """The newest setup file found, and the ETag it came with (central/infra/setup_file_store.py)."""

    def etag_within(self, tx: Transaction) -> str | None: ...

    def found_within(self, tx: Transaction, document: Document, *, etag: str | None, now: float) -> None: ...


class SyncSetupFileHandler:
    """Implements `Handler[SyncSetupFile, None]`."""

    def __init__(self, *, files: RepositoryFiles, found: FoundSetupFile, transactions: Transactions, clock: Clock) -> None:
        self._files = files
        self._found = found
        self._transactions = transactions
        self._clock = clock

    async def handle(self, job: SyncSetupFile) -> None:
        etag = await self._within(self._found.etag_within)
        read = await self._files.read_file(SETUP_FILE, etag=etag, max_bytes=MAX_FILE_BYTES)
        if read is None:
            return
        try:
            document = document_of(read.body)
        except NotASetupFile as error:
            LOG.warning("the setup file in the repository can't be used: %s", error)
            return
        now = self._clock.utc()
        await self._within(lambda tx: self._found.found_within(tx, document, etag=read.etag, now=now))

    async def _within(self, body: Callable[[Transaction], T]) -> T:
        def run() -> T:
            with self._transactions.begin() as tx:
                return body(tx)
        return await asyncio.to_thread(run)


__all__ = ["SETUP_FILE", "FoundSetupFile", "SyncSetupFileHandler"]
