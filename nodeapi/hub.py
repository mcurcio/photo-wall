"""Central's side of one Node, per pipe, and of the wall: NodeLink and WallWriter.

A NodeLink holds one client in the Node's hub account and one pipe. It finds what the Node has from
the streams themselves (names, then each description with no options: never a reply that grows with
stream state), drains every event and state stream of its pipe through cursor readers from
Central's own cursors, and calls and discovers the pipe's components. Every read item is committed
with its cursor in one store transaction: a gap row (a count, or "unknown" when an epoch ended), the
raw record keyed (stream, epoch, sequence) with its message id, then the cursor. A crash mid-commit
resumes from the store's cursor; a repeat is idempotent. Central records before it judges.

A NodeLink also asserts Central's documents into each desired bucket of its pipe, by diff against
Central's own last write per key (`LinkStore.own_tokens`): only a key whose projection changed, or
every key in an epoch Central has not written. Each put is conditional on Central's own token, or on
"absent" in a new epoch. A conflict re-reads the key: Central's own value (an earlier write whose
acknowledgement was lost) gives Central its token; any other writer's value is adopted as Central's
for that projection and logged (`document_adopted`), so Central never overwrites it until its
projection changes again. A key the bucket's table does not list (rollout skew), or a value
past its size, is refused before sending and logged (`document_refused`); every reconcile tries it
again, so the release that lists it (a new `birth`) gets it, and logs it once per table. Besides every reconcile, a running link
asserts every desired bucket of its pipe each time its `DocumentSource.changed()` returns, so a
projection change reaches the Node without waiting for a reconcile.
When a bucket's table changes in an epoch Central has written, every key Central owns there is put
again (an adopted key is left), so a shrink never leaves a listed key without its value.

The link reconciles when it comes up, when a reader is lost or its stream goes absent, when a new
`birth` is drained, and when the bus's stream names differ from those its last reconcile listed: a
line created after it is drained within about 2 s. `run_link` is the one way
Central runs a NodeLink: it owns the client (Central imports no NATS type), connects as Central's
user in the Node's account, and connects again until stopped. A NodeLink keeps Central's time
(`clock`) of the last read the Node's bus answered and tells the store of it once, when it loses the
Node (`LinkStore.unreached`): the Node's last heard, never written per read.

A NodeWatch reads one Node's state, every line of both pipes, for a reader that keeps it in memory
(the web process, decision 0042): each subject's newest value, then each change, through the link's
own pull reader, recording nothing. `run_node_watch` runs one as `run_link` runs a link.

WallWriter keeps WALL in the hub's wall account: absent (the hub restarted empty), it is created at
Central's mark + 1 + WALL_MARGIN and every wall document is put again. The mark is recorded after
each acknowledgement, so a crash between the two loses at most the writes in flight, which the
margin covers: no Node mirror is ever ahead of the new WALL's first sequence. A put
is content-keyed: a key that already holds the value is not written again.

Central reaches the hub only through the connection-owning entries here (`run_link`, `HubAdmin`,
`WallWriter.connect`), so it names no NATS type: every one of them connects once or raises
`HubUnavailable` at once, and once connected reconnects forever. `HubAdmin` is Fleet's system-account
client: the running server's identity (new at every hub start), the reload Fleet sends after it
rewrites the hub's configuration, the accounts holding a leaf, and closing the leaf of an account the
configuration no longer lists.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Protocol

import nats
import nats.errors
import nats.micro
from nats.aio.msg import Msg
from nats.js.errors import APIError, NoStreamResponseError, NotFoundError
from nats.micro.service import ServiceConfig

from contracts.central_api import BIRTH_KEY as CENTRAL_BIRTH_KEY
from contracts.central_api import (
    CENTRAL_COMPONENT,
    CENTRAL_STATE_PREFIX,
    CENTRAL_STATE_STREAM,
    CENTRAL_STATE_TABLE,
    CENTRAL_USER,
    HOME_ASSISTANT_ACCOUNT,
    HOME_ASSISTANT_STATES_PREFIX,
    HOME_ASSISTANT_STATES_STREAM,
    STATES_EPOCH_KEY,
    CentralBirth,
    StatesEpoch,
    encode_central_state,
)
from contracts.home_assistant import GalleriaConnection
from contracts.node_link import (
    CENTRAL_INBOX_PREFIX,
    CENTRAL_WRITER,
    METHOD_TOKEN,
    NODE_DOMAIN,
    STORE_LINES,
    WALL_STREAM,
    WALL_WRITER_USER,
    Pipe,
    central_user,
)
from contracts.time import Clock, SystemClock
from nodeapi.buffers import (
    BIRTH_KEY,
    KV_OPERATION_HEADER,
    PIPE_KEY,
    KeyTable,
    Role,
    central_state_bucket,
    declare,
    home_assistant_states_bucket,
    role_of,
    table_of,
    wall_config,
)
from nodeapi.documents import ABSENT, Absent, Conflict, DocumentRefused, DocumentWriter
from nodeapi.envelope import (
    SERVICE_ERROR_HEADER,
    MethodCall,
    MethodHandler,
    caller_headers,
    writer_of,
)
from nodeapi.epoch import Token, epoch_of
from nodeapi.pull import Batch, CursorReader, Gap, Read, StartAt, StreamAbsent

if TYPE_CHECKING:
    from nats.aio.client import Client

log = logging.getLogger(__name__)


class HubUnavailable(Exception):
    """The hub did not answer (down, restarting, refused). Raised instead of any nats error by every
    entry below and by WallWriter.ensure/put; a store error still propagates as itself."""


HUB_RELOAD_REQUESTS: Final = 2   # a reload-added account's service imports are wired only by the second


class LinkStore(Protocol):
    async def cursors(self) -> Mapping[str, Token]: ...           # every stream this Node and pipe has a cursor for

    async def commit(self, stream: str, batch: Batch) -> None: ...
        # one transaction: gap rows first, raw records keyed (stream, epoch, seq) with their message id,
        # then batch.cursor (None: the stream's cursor is removed); a repeat is idempotent

    async def action(self, kind: str, body: Mapping[str, object]) -> None: ...   # the action log

    async def own_tokens(self, stream: str) -> Mapping[str, tuple[str, Token]]: ...
        # key -> (digest, token) of Central's last write of each key of one desired bucket

    async def wrote(self, stream: str, key: str, digest: str, token: Token) -> None: ...

    async def reached(self, epochs: Mapping[str, str]) -> None: ...
        # after every reconcile that succeeded: the pipe's streams now (stream -> epoch). One transaction:
        # every state kept of this pipe whose stream is not listed or whose epoch differs is dropped, then
        # the pipe is marked reached. Nothing is written when nothing changes.

    async def unreached(self, last_heard: float | None = None) -> None: ...
        # when a link starts, loses its client, or fails to reconcile or to read: the pipe is not reached.
        # Written only on a change. Never by a link asked to stop: `NodeLink.run`. `last_heard`: Central's
        # clock (`Clock.utc`) at the last read of this pipe the Node's bus answered in the link run that
        # ended (None: it read nothing, and the time already kept stands). Called once per unreach,
        # never per read.


class DocumentSource(Protocol):
    """Central's projection of one Node's desired documents, one source per (Node, pipe) link."""

    async def documents(self, stream: str) -> Mapping[str, bytes]: ...   # Central's projection for one desired bucket

    async def changed(self) -> None: ...
        # returns once any of this source's projections may differ from its last `documents`
        # answer (a hint: a spurious return costs one diff, a missed one waits for the next
        # reconcile); a source that never changes never returns. NodeLink.run awaits it while
        # attached and then asserts every desired bucket of its pipe (slice T1).


DRAIN_BATCH: Final = 64
DRAIN_TIMEOUT_SECONDS: Final = 1.0
_BACKOFF: Final = (0.1, 2.0)          # first and largest wait while the link is down
_NAMES_SECONDS: Final = _BACKOFF[1]   # how often a running link lists the bus's stream names
_REQUEST_SECONDS: Final = 5.0
_DISCOVER_SECONDS: Final = .5


class NodeLink:
    """One Node, one pipe: reconcile, drain, assert, call, discover."""

    def __init__(self, client: Client, pipe: Pipe, store: LinkStore, documents: DocumentSource, *,
                 clock: Clock | None = None) -> None:
        """`clock` (default SystemClock()) times each read the Node's bus answered (`_heard`)."""
        self._client = client
        self._clock = clock or SystemClock()
        self._read_at: float | None = None                  # Central's clock at the last answered read
        self._pipe = Pipe(pipe)
        self._store = store
        self._documents = documents
        self._jetstream = client.jetstream(domain=NODE_DOMAIN)
        self._readers: dict[str, CursorReader] = {}
        self._state_streams: set[str] = set()
        self._listed: frozenset[str] = frozenset()        # the names the last reconcile listed
        self._tables: dict[str, tuple[str, str]] = {}      # desired bucket -> (epoch, table) last asserted against
        self._refused: set[tuple[str, tuple[str, str], str, str]] = set()   # (bucket, described, key, reason) logged
        self._desired: tuple[str, ...] = ()                 # the pipe's desired buckets the last reconcile listed

    async def reconcile(self) -> Mapping[str, str]:
        """Stream -> epoch for every events and state stream of this pipe. A cursor whose stream is
        gone is committed as Gap(epoch, seq, None) with no cursor; a reader is kept per stream. Then
        every desired bucket of this pipe is asserted (a no-op for one Central is current in)."""
        epochs: dict[str, str] = {}
        desired: list[str] = []
        names = await self._stream_names()
        self._heard()
        self._listed = frozenset(names)
        for name in names:
            try:
                info = await self._jetstream.stream_info(name)
            except NotFoundError:
                continue
            role = role_of(info.config)
            if (info.config.metadata or {}).get(PIPE_KEY) != self._pipe.value:
                continue
            if role is Role.DESIRED:
                desired.append(name)
            if role not in (Role.EVENTS, Role.STATE):
                continue
            epochs[name] = epoch_of(info)
            if role is Role.STATE:
                self._state_streams.add(name)
        cursors = await self._store.cursors()
        for stream, cursor in cursors.items():
            if stream not in epochs:
                await self._store.commit(stream, Batch((Gap(cursor.epoch, cursor.seq, None),), None, False))
        for stream in [stream for stream in self._readers if stream not in epochs]:
            await self._readers.pop(stream).close()
        for stream in epochs:
            if stream not in self._readers:
                self._readers[stream] = CursorReader(self._client, stream, cursors.get(stream), domain=NODE_DOMAIN)
        self._desired = tuple(desired)
        for stream in desired:
            with contextlib.suppress(NotFoundError):   # pruned meanwhile: nothing to assert into
                await self.assert_documents(stream)
        return MappingProxyType(epochs)

    async def assert_documents(self, stream: str) -> None:
        """Put each of Central's documents for one desired bucket whose digest differs from Central's
        own last write in the stream's current epoch, conditional on that write's token, or on
        ABSENT when Central has none in this epoch. When the bucket's table differs from the one this
        link last asserted against in the same epoch, a key Central owns with an unchanged digest is
        put again too, unless its value is another writer's (adopted). A document the table refuses
        is not sent: `document_refused` is logged, once per key and table, and the next assert tries it again."""
        writer = await DocumentWriter.bind(self._client, stream, writer=CENTRAL_WRITER, domain=NODE_DOMAIN)
        described = (writer.epoch, writer.table.encoded())
        last = self._tables.get(stream)
        changed = last is not None and last[0] == described[0] and last[1] != described[1]
        own = await self._store.own_tokens(stream)
        for key, value in (await self._documents.documents(stream)).items():
            digest = _digest(value)
            held = own.get(key)
            if held is not None and held[1].epoch == writer.epoch:
                expect: Token | Absent = held[1]
                if held[0] == digest:
                    if not changed:
                        continue
                    found = await writer.read(key)
                    if found is not None and found.writer != CENTRAL_WRITER:   # adopted: left as it is
                        continue
            else:
                expect = ABSENT
            try:
                await self._assert_one(writer, stream, key, value, digest, expect)
            except DocumentRefused as refused:   # rollout skew, or past a shrunk size
                logged = (stream, described, key, str(refused))
                if logged not in self._refused:
                    self._refused.add(logged)
                    await self._store.action("document_refused", {"stream": stream, "key": key, "reason": str(refused)})
        self._tables[stream] = described

    async def _assert_one(self, writer: DocumentWriter, stream: str, key: str, value: bytes, digest: str,
                          expect: Token | Absent) -> None:
        while True:
            try:
                token = await writer.put(key, value, expect=expect)
                break
            except Conflict:
                found = await writer.read(key)
            if found is None:   # nothing there (a new epoch under the write): write it fresh
                expect = ABSENT
            elif found.writer == CENTRAL_WRITER:   # Central's own write, its acknowledgement lost
                if _digest(found.value) == digest:
                    token = found.token
                    break
                expect = found.token
            else:   # another writer's value: Central's for this projection, flagged to the operator
                await self._store.wrote(stream, key, digest, found.token)
                await self._store.action("document_adopted", {"stream": stream, "key": key, "writer": found.writer})
                return
        await self._store.wrote(stream, key, digest, token)

    async def run(self, stop: asyncio.Event) -> None:
        """Reconcile, then drain every stream until `stop` or the client closes, asserting the pipe's
        desired buckets whenever the document source changes. Reconcile again when a batch was
        `recreated`, a stream went absent, a new `birth` revision was drained, the bus's stream names
        changed, or a read failed. A store error propagates (Central's process is the thing that
        failed); a link that is down is retried with backoff.

        The store is told when the Node is reached: never before this link's first reconcile, and not
        between a read or a reconcile that failed and the next reconcile that succeeds, which names the
        streams' epochs, so a state of a bus that has ended is never taken for the Node's. A link
        asked to stop leaves the mark as it is: in a rolling deploy another worker's link holds the
        same Node, and that Central's worker stopped is read from its own heartbeat."""
        delay = _BACKOFF[0]
        await self._store.unreached(self._read_at)
        try:
            while not stop.is_set() and not self._client.is_closed:
                try:
                    epochs = await self.reconcile()
                except (nats.errors.Error, asyncio.TimeoutError) as error:
                    log.info("reconcile: %r", error)
                    await self._store.unreached(self._read_at)
                    await _pause(stop, delay)
                    delay = min(delay * 2, _BACKOFF[1])
                    continue
                await self._store.reached(epochs)
                if not self._readers:   # nothing attached yet: look again
                    await _pause(stop, _BACKOFF[1])
                    continue
                again, failed = asyncio.Event(), asyncio.Event()
                drains = [asyncio.create_task(self._follow(stream, reader, stop, again, failed))
                          for stream, reader in self._readers.items()]
                looking = asyncio.create_task(self._look(stop, again))
                asserting = asyncio.create_task(self._assert_on_change())
                drained = asyncio.gather(*drains)
                try:
                    await asyncio.wait((drained, asserting), return_when=asyncio.FIRST_COMPLETED)
                    if asserting.done():
                        asserting.result()   # a store error propagates as from the drains
                    await drained
                finally:
                    for task in (*drains, looking, asserting):
                        task.cancel()
                    await asyncio.gather(drained, looking, asserting, return_exceptions=True)
                if failed.is_set():   # a link whose reads fail while it reconciles never spins
                    await _pause(stop, delay)
                    delay = min(delay * 2, _BACKOFF[1])
                else:
                    delay = _BACKOFF[0]
            if not stop.is_set():
                await self._store.unreached(self._read_at)   # the client closed under the link
        finally:
            if not self._client.is_closed:
                for reader in self._readers.values():
                    await reader.close()

    async def _assert_on_change(self) -> None:
        """Each time the source says its projections may have changed, assert every desired bucket of
        this pipe the last reconcile listed. A hub that does not answer is logged and the next change
        tries again (as does the next reconcile); a store error propagates. Runs until cancelled with
        the drains."""
        while True:
            await self._documents.changed()
            for stream in self._desired:
                try:
                    await self.assert_documents(stream)
                except (nats.errors.Error, asyncio.TimeoutError) as error:   # pruned, or the link is down
                    log.info("assert %s: %r", stream, error)

    async def _look(self, stop: asyncio.Event, again: asyncio.Event) -> None:
        """Set `again` once the bus's stream names differ from those the last reconcile listed: a line
        applied after it. Polled (one bounded STREAM.NAMES reply), since nothing on the Node may send
        toward the hub."""
        while not stop.is_set() and not again.is_set():
            await _pause(stop, _NAMES_SECONDS)
            try:
                names = frozenset(await self._stream_names())
                self._heard()
                if names != self._listed:
                    again.set()
            except (nats.errors.Error, asyncio.TimeoutError) as error:   # the drains see the link down too
                log.info("names: %r", error)

    async def _follow(self, stream: str, reader: CursorReader, stop: asyncio.Event, again: asyncio.Event,
                      failed: asyncio.Event) -> None:
        """Read and commit until `stop` or `again`; each read finishes with its commit, so a reader
        never stands past what the store holds except across a store error. A read that fails ends
        the round (`failed`, and the Node is not reached): the link reconciles before it is trusted
        again; the reader and its cursor are kept."""
        committed = reader.cursor
        while not stop.is_set() and not again.is_set():
            try:
                batch = await reader.read(DRAIN_BATCH, timeout=DRAIN_TIMEOUT_SECONDS)
            except StreamAbsent:
                again.set()
                return
            except (nats.errors.Error, asyncio.TimeoutError) as error:
                if not self._client.is_closed:
                    log.info("drain %s: %r", stream, error)
                    await self._store.unreached(self._read_at)
                failed.set()
                again.set()
                return
            if batch.items or not batch.recreated:   # an answer; a silent pull is an empty `recreated` one
                self._heard()
            if batch.items or batch.cursor != committed:
                await self._store.commit(stream, batch)
                committed = batch.cursor
            born = stream in self._state_streams and any(
                isinstance(item, Read) and item.subject.rsplit(".", 1)[-1] == BIRTH_KEY for item in batch.items)
            if batch.recreated or born:
                again.set()

    def _heard(self) -> None:
        """The Node's bus answered a read: Central's time of it, told the store at the next `unreached`."""
        self._read_at = self._clock.utc()

    async def call(self, component: str, method: str, payload: bytes, *, timeout: float) -> bytes:
        """Call `<component>.method.<method>` as Central; the outcome goes to the action log. No
        responder, no answer within `timeout` or a link down raise HubUnavailable."""
        line = STORE_LINES.get(component)
        if line is None or line.pipe is not self._pipe:
            raise ValueError("call_outside_pipe")
        body = {"component": component, "method": method}
        try:
            reply = await _call(self._client, component, method, payload, timeout=timeout)
        except (nats.errors.Error, asyncio.TimeoutError) as error:
            await self._store.action("call", {**body, "outcome": type(error).__name__})
            raise HubUnavailable(f"call {component}.{method}: {error!r}") from error
        code = (reply.headers or {}).get(SERVICE_ERROR_HEADER)
        await self._store.action("call", {**body, "outcome": "ok" if code is None else f"error {code}"})
        return reply.data

    async def discover(self) -> list[Mapping[str, object]]:
        """Every instance's $SRV.INFO answer for this pipe's components, into the action log."""
        services: list[Mapping[str, object]] = []
        for line in STORE_LINES.values():
            if line.pipe is self._pipe:
                services += await self._gather(f"$SRV.INFO.{line.name}")
        await self._store.action("discover", {"services": services})
        return services

    async def _stream_names(self) -> list[str]:
        return await _stream_names(self._client)

    async def _gather(self, subject: str) -> list[Mapping[str, object]]:
        """Every reply to one request within _DISCOVER_SECONDS, on a wildcard inbox (the hub lets
        Central subscribe to no literal one)."""
        inbox = self._client.new_inbox()
        subscription = await self._client.subscribe(inbox + ".*")
        replies = []
        try:
            await self._client.publish(subject, b"", reply=inbox + ".r")
            deadline = time.monotonic() + _DISCOVER_SECONDS
            while (left := deadline - time.monotonic()) > 0:
                try:
                    message = await subscription.next_msg(timeout=left)
                except nats.errors.TimeoutError:
                    break
                with contextlib.suppress(ValueError):
                    replies.append(json.loads(message.data))
        finally:
            await subscription.unsubscribe()
        return replies


async def run_link(url: str, serial: str, pipe: Pipe, store: LinkStore, documents: DocumentSource,
                   stop: asyncio.Event, *, clock: Clock | None = None,
                   linked: Callable[[NodeLink | None], None] | None = None) -> None:
    """One Node's link on one pipe, as Central's user in the Node's hub account (central_user(serial),
    inboxes under CENTRAL_INBOX_PREFIX): connect, retrying with the NodeLink backoff until `stop`; run
    NodeLink(...).run(stop); connect again if the client closed; close the client on `stop`. The client
    reconnects forever. A store error propagates (Central's process is what failed); a hub that does not
    answer never raises out of here. Callers never see a nats type. `linked` is handed each NodeLink
    while it runs (for `call`) and None once it ended; `clock` (default SystemClock()) times the reads each
    NodeLink tells the store of when it loses the Node (`LinkStore.unreached`). The pipe is not reached
    until a link has read it, so what an earlier process marked goes before the first connect."""
    delay = _BACKOFF[0]
    await store.unreached()
    while not stop.is_set():
        try:
            client = await _connect(url, central_user(serial), inbox_prefix=CENTRAL_INBOX_PREFIX)
        except HubUnavailable as error:
            log.info("link %s %s: connect: %s", pipe, serial, error)
            await _pause(stop, delay)
            delay = min(delay * 2, _BACKOFF[1])
            continue
        delay = _BACKOFF[0]
        link = NodeLink(client, pipe, store, documents, clock=clock)
        if linked is not None:
            linked(link)
        try:
            await link.run(stop)
        finally:
            if linked is not None:
                linked(None)
            await _close(client)
        await _pause(stop, _BACKOFF[0])   # the client closed under the link: connect again


class StateSink(Protocol):
    """Where a NodeWatch hands what one Node states (decision 0042): its state streams' newest values,
    never recorded by the watch itself."""

    def epochs(self, epochs: Mapping[str, str]) -> None:
        """Every state stream the Node's bus holds now, stream -> epoch: a stream not named, or named in
        another epoch than the values held for it, has ended and its values are dropped."""

    def stated(self, stream: str, reads: Sequence[Read]) -> None:
        """Values the Node stated on `stream`, in its order: each the newest for its subject so far."""


class NodeWatch:
    """One Node's state, every line of both pipes, read for a reader that keeps it in memory
    (decision 0042, step 1): beside the worker's NodeLinks, never instead of them. It records nothing,
    keeps no cursor across a connection and asserts no document: each state stream is read from each
    subject's newest value (`StartAt.LAST_PER_SUBJECT`) and then followed. A stream's new epoch (the
    Node's bus started anew) starts it again at each subject's newest, and the sink drops the old
    epoch's values. Reads are the link's (`CursorReader`, a pull on a wildcard inbox within the
    connection's byte budget), so a watch is held to the same leaf contract as a link."""

    def __init__(self, client: Client, sink: StateSink) -> None:
        self._client = client
        self._sink = sink
        self._jetstream = client.jetstream(domain=NODE_DOMAIN)
        self._readers: dict[str, CursorReader] = {}
        self._listed: frozenset[str] = frozenset()

    async def reconcile(self) -> Mapping[str, str]:
        """Stream -> epoch for every state stream on the Node's bus, handed to the sink; a reader is
        kept per stream, and one whose stream is gone is closed."""
        epochs: dict[str, str] = {}
        names = await _stream_names(self._client)
        self._listed = frozenset(names)
        for name in names:
            try:
                info = await self._jetstream.stream_info(name)
            except NotFoundError:
                continue
            if role_of(info.config) is Role.STATE:
                epochs[name] = epoch_of(info)
        for stream in [stream for stream in self._readers if stream not in epochs]:
            await self._readers.pop(stream).close()
        for stream in epochs:
            if stream not in self._readers:
                self._readers[stream] = CursorReader(self._client, stream, None, start=StartAt.LAST_PER_SUBJECT,
                                                     domain=NODE_DOMAIN)
        self._sink.epochs(epochs)
        return MappingProxyType(epochs)

    async def call(self, component: str, method: str, payload: bytes, *, timeout: float) -> bytes:
        """Call `<component>.method.<method>` as Central. No responder, no answer within `timeout` or a link down
        raise HubUnavailable. While the connection is down nothing is sent: the client would keep the call and deliver
        it on reconnect, long after its caller was told that it got no answer. A watch records nothing."""
        if not self._client.is_connected:
            raise HubUnavailable(f"call {component}.{method}: not connected")
        try:
            return (await _call(self._client, component, method, payload, timeout=timeout)).data
        except (nats.errors.Error, asyncio.TimeoutError) as error:
            raise HubUnavailable(f"call {component}.{method}: {error!r}") from error

    async def run(self, stop: asyncio.Event) -> None:
        """Reconcile, then follow every state stream until `stop` or the client closes; reconcile again
        when a stream went absent, a read failed or the bus's stream names changed. A sink error
        propagates; a Node that does not answer is retried with backoff, its values kept."""
        delay = _BACKOFF[0]
        try:
            while not stop.is_set() and not self._client.is_closed:
                try:
                    await self.reconcile()
                except (nats.errors.Error, asyncio.TimeoutError) as error:
                    log.info("watch reconcile: %r", error)
                    await _pause(stop, delay)
                    delay = min(delay * 2, _BACKOFF[1])
                    continue
                if not self._readers:   # no line applied yet: look again
                    await _pause(stop, _BACKOFF[1])
                    continue
                again, failed = asyncio.Event(), asyncio.Event()
                follows = [asyncio.create_task(self._follow(stream, reader, stop, again, failed))
                           for stream, reader in self._readers.items()]
                looking = asyncio.create_task(self._look(stop, again))
                try:
                    await asyncio.gather(*follows)
                finally:
                    looking.cancel()
                    await asyncio.gather(looking, return_exceptions=True)
                if failed.is_set():
                    await _pause(stop, delay)
                    delay = min(delay * 2, _BACKOFF[1])
                else:
                    delay = _BACKOFF[0]
        finally:
            if not self._client.is_closed:
                for reader in self._readers.values():
                    await reader.close()

    async def _look(self, stop: asyncio.Event, again: asyncio.Event) -> None:
        """Set `again` once the bus's stream names differ from those the last reconcile listed."""
        while not stop.is_set() and not again.is_set():
            await _pause(stop, _NAMES_SECONDS)
            try:
                if frozenset(await _stream_names(self._client)) != self._listed:
                    again.set()
            except (nats.errors.Error, asyncio.TimeoutError) as error:   # the follows see it too
                log.info("watch names: %r", error)

    async def _follow(self, stream: str, reader: CursorReader, stop: asyncio.Event, again: asyncio.Event,
                      failed: asyncio.Event) -> None:
        while not stop.is_set() and not again.is_set():
            try:
                batch = await reader.read(DRAIN_BATCH, timeout=DRAIN_TIMEOUT_SECONDS)
            except StreamAbsent:
                again.set()
                return
            except (nats.errors.Error, asyncio.TimeoutError) as error:
                if not self._client.is_closed:
                    log.info("watch %s: %r", stream, error)
                failed.set()
                again.set()
                return
            reads = [item for item in batch.items if isinstance(item, Read)]
            if reads:
                self._sink.stated(stream, reads)


async def run_node_watch(url: str, serial: str, sink: StateSink, stop: asyncio.Event, *,
                         watching: Callable[[NodeWatch | None], None] = lambda _: None) -> None:
    """One Node's NodeWatch, as Central's user in the Node's hub account (the user `run_link` connects
    as, inboxes under CENTRAL_INBOX_PREFIX): connect, retrying with backoff until `stop`; run the watch;
    connect again if the client closed; close the client on `stop`. A sink error propagates; a hub that
    does not answer never raises out of here. `watching` is handed each NodeWatch while it runs (for
    `call`) and None once it ended."""
    delay = _BACKOFF[0]
    while not stop.is_set():
        try:
            client = await _connect(url, central_user(serial), inbox_prefix=CENTRAL_INBOX_PREFIX)
        except HubUnavailable as error:
            log.info("watch %s: connect: %s", serial, error)
            await _pause(stop, delay)
            delay = min(delay * 2, _BACKOFF[1])
            continue
        delay = _BACKOFF[0]
        watch = NodeWatch(client, sink)
        watching(watch)
        try:
            await watch.run(stop)
        finally:
            watching(None)
            await _close(client)
        await _pause(stop, _BACKOFF[0])


async def _call(client: Client, component: str, method: str, payload: bytes, *, timeout: float) -> Msg:
    return await client.request(f"{component}.{METHOD_TOKEN}.{method}", payload, timeout=timeout,
                                headers=caller_headers(CENTRAL_WRITER))


async def _stream_names(client: Client) -> list[str]:
    """Every stream name on the Node's bus, page by page (one bounded STREAM.NAMES reply each)."""
    names: list[str] = []
    while True:
        reply = await client.request(f"$JS.{NODE_DOMAIN}.API.STREAM.NAMES",
                                     json.dumps({"offset": len(names)}).encode(), timeout=_REQUEST_SECONDS)
        answer = json.loads(reply.data)
        if "error" in answer:
            raise APIError.from_error(answer["error"])
        page = answer.get("streams") or []
        names += page
        if not page or len(names) >= answer.get("total", 0):
            return names


async def _connect(url: str, user: str, **options: object) -> Client:
    """A client as `user` (its password is its name: a selector, not a secret). It connects now or
    raises HubUnavailable (two attempts), so a caller's own loop sees `stop`; once connected it
    reconnects forever. nats-py has no option for the pair: a negative attempt count loops inside
    `connect` while the hub is away, so the count is lifted once connected (it is read at every
    reconnect attempt, and a successful connect reset the server's count to 0)."""
    async def logged(error: Exception) -> None:
        log.debug("hub %s: %r", user, error)

    try:
        client = await nats.connect(servers=[url], user=user, password=user, allow_reconnect=True,
                                    max_reconnect_attempts=1, reconnect_time_wait=_BACKOFF[0],
                                    connect_timeout=2, error_cb=logged, **options)
    except (OSError, nats.errors.Error) as error:   # TimeoutError is an OSError
        raise HubUnavailable(f"{user}: {error!r}") from error
    client.options["max_reconnect_attempts"] = -1
    return client


async def _close(client: Client) -> None:
    """Close a client, best effort: it never raises. nats-py's close can fail on a socket the hub
    already closed (a TypeError from the transport, seen when a reload removed the account), and a
    failed close must never end the caller, which only lets the client go."""
    try:
        await asyncio.wait_for(client.close(), _REQUEST_SECONDS)
    except Exception as error:   # nothing to recover: the client is dropped either way
        log.debug("close: %r", error)


@contextlib.contextmanager
def _answered() -> Iterator[None]:
    """The hub not answering a request, as HubUnavailable. Wraps hub requests only, never a store
    call, so a store error propagates as itself."""
    try:
        yield
    except (OSError, nats.errors.Error) as error:
        raise HubUnavailable(repr(error)) from error


class HubAdmin:
    """Fleet's system-account client of the hub."""

    def __init__(self, client: Client) -> None:
        self._client = client

    @classmethod
    async def connect(cls, url: str, user: str) -> HubAdmin:
        """Connected as `user` of the system account, or HubUnavailable; reconnects forever once connected."""
        return cls(await _connect(url, user))

    async def identity(self) -> str:
        """The running server's id ($SYS.REQ.SERVER.PING.IDZ): new at every hub start."""
        return str((await self._ask("$SYS.REQ.SERVER.PING.IDZ"))["id"])

    async def reload(self) -> None:
        """HUB_RELOAD_REQUESTS reload requests to the running server, each answered once applied. A
        refused reload (a configuration the server rejects) is HubUnavailable: the hub kept its last."""
        subject = f"$SYS.REQ.SERVER.{await self.identity()}.RELOAD"
        for _ in range(HUB_RELOAD_REQUESTS):
            answer = await self._ask(subject)
            if answer.get("error"):
                raise HubUnavailable(f"reload refused: {answer['error']}")

    async def linked(self) -> frozenset[str]:
        """The account names holding a leaf ($SYS.REQ.SERVER.PING.LEAFZ)."""
        return frozenset(leaf["account"] for leaf in await self._leafs())

    async def unlink(self, accounts: Collection[str]) -> None:
        """Close every leaf holding one of `accounts` ($SYS.REQ.SERVER.<id>.KICK). A reload that
        removes an account keeps the leaf already linked in it (nats-server 2.15.0); once closed, the
        Node's redial is refused while the account is absent."""
        leafs = [leaf for leaf in await self._leafs() if leaf["account"] in accounts]
        if not leafs:
            return
        subject = f"$SYS.REQ.SERVER.{await self.identity()}.KICK"
        for leaf in leafs:
            answer = await self._ask(subject, {"cid": leaf["id"]})
            if answer.get("error"):   # already gone: nothing to close
                log.info("unlink %s: %s", leaf["account"], answer["error"])

    async def _leafs(self) -> list[dict]:
        answer = await self._ask("$SYS.REQ.SERVER.PING.LEAFZ")
        return (answer.get("data") or {}).get("leafs") or []

    async def close(self) -> None:
        await _close(self._client)

    async def _ask(self, subject: str, body: Mapping[str, object] | None = None) -> dict:
        payload = b"" if body is None else json.dumps(body).encode()
        with _answered():
            reply = await self._client.request(subject, payload, timeout=_REQUEST_SECONDS)
        return json.loads(reply.data)


async def _pause(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(asyncio.TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


WALL_MARGIN: Final = 1024   # K: more than the wall writes ever in flight between an ack and its mark


class WallMarks(Protocol):
    async def mark(self) -> int: ...                       # the highest WALL sequence Central recorded; 0 for none

    async def record_mark(self, seq: int) -> None: ...

    async def wall_documents(self) -> Mapping[str, bytes]: ...   # Central's wall documents, key -> value


class WallWriter:
    """Central's one writer of the hub's WALL, inside the wall table."""

    def __init__(self, client: Client, table: KeyTable, marks: WallMarks) -> None:
        wall_config(table, first_seq=1)   # ValueError("wall_table_over_budget") at construction
        self._client = client
        self._table = table
        self._marks = marks
        self._writer: DocumentWriter | None = None

    @classmethod
    async def connect(cls, url: str, table: KeyTable, marks: WallMarks) -> WallWriter:
        """A writer on its own client as WALL_WRITER_USER, or HubUnavailable; reconnects forever once
        connected. The table is checked before the hub is dialled."""
        wall_config(table, first_seq=1)
        return cls(await _connect(url, WALL_WRITER_USER), table, marks)

    async def close(self) -> None:
        """Close the writer's client."""
        await _close(self._client)

    async def ensure(self) -> bool:
        """Create WALL at mark + 1 + WALL_MARGIN if it is absent and put every wall document again;
        True when this call created it. Create-if-absent is race-safe with another Central. A WALL
        whose key table is not this writer's (a hub that outlived a Central upgrade adding a key) is
        deleted and created again the same way, past the mark, so the Nodes' mirrors carry on and no
        key the table gained is refused forever."""
        jetstream = self._client.jetstream()
        with _answered():
            try:
                info = await jetstream.stream_info(WALL_STREAM)
                absent = False
            except NotFoundError:
                absent = True
        if not absent:
            found = table_of(info.config)
            if found is None or found.encoded() != self._table.encoded():
                log.warning("WALL's key table %s is not Central's %s: WALL is created again past the mark",
                            None if found is None else found.encoded(), self._table.encoded())
                with _answered():
                    with contextlib.suppress(NotFoundError):   # another Central deleted it first
                        await jetstream.delete_stream(WALL_STREAM)
                absent = True
        created = False
        if absent:
            first = await self._marks.mark() + 1 + WALL_MARGIN
            with _answered():
                created = await declare(jetstream, wall_config(self._table, first_seq=first))
        with _answered():
            self._writer = await DocumentWriter.bind(self._client, WALL_STREAM, writer=CENTRAL_WRITER)
        if created:
            for key, value in (await self._marks.wall_documents()).items():
                await self.put(key, value)
        return created

    async def put(self, key: str, value: bytes) -> int:
        """Write one wall document, admitted by the table; the mark is recorded after the ack. WALL
        has one writer, Central, so a conflict (another Central instance) re-reads and writes again.
        Content-keyed: when the key already holds exactly `value`, nothing is written and the held
        value's sequence is answered, so a writer may put whenever it is unsure (safe to repeat) and
        a put never depends on what any process remembers having written."""
        if self._writer is None:
            raise RuntimeError("wall_writer_not_ensured")
        while True:
            with _answered():
                found = await self._writer.read(key)
                if found is not None and found.value == value:
                    return found.token.seq
                try:
                    token = await self._writer.put(key, value, expect=ABSENT if found is None else found.token)
                    break
                except Conflict:
                    continue
        await self._marks.record_mark(token.seq)
        return token.seq


# ---- Central on its own hub (contracts/central_api.py; the Home Assistant system design) ----


@dataclass(frozen=True)
class Heard:
    """One newest value of Home Assistant's states bucket: the entity id (the subject past
    HOME_ASSISTANT_STATES_PREFIX) and its raw value (None: the key was deleted or purged, a value
    with the KV-Operation header). The value is undecoded: its reader judges it."""
    entity: str
    value: bytes | None


class CentralState(Protocol):
    """Central's state on its hub, as Central's own services compute it now (one source of truth:
    Central's database; the bucket is a copy any reader may trust only while Central runs)."""

    async def values(self) -> Mapping[str, bytes]: ...
        # every key of CENTRAL_STATE_TABLE but BIRTH_KEY and STATES_EPOCH_KEY -> its encoded value now

    async def changed(self) -> None: ...
        # returns when any value may have changed since the previous return (or at once the first time)


class ListenedStates(Protocol):
    """Where Central's hub session hands Home Assistant's states (Central's Home Assistant adapter)."""

    async def heard(self, epoch: str, items: Sequence[Heard]) -> None: ...
        # the newest value of each key in one read, in stream order, from the bucket's epoch `epoch`;
        # raising re-reads the same items after a backoff (a database away loses nothing)

    async def closed(self, connection: GalleriaConnection) -> None: ...
        # a connection of the door's user (HOME_ASSISTANT_USER) to the hub closed, as the hub's
        # disconnect event names it (its server's id, its client id); the listener judges whether it
        # is the one Galleria's latest birth names (BUILD.md Q3 B); raising hands the same close
        # again after a backoff

    async def hub_is(self, server: str) -> None: ...
        # Central's client is attached to the hub whose INFO server_id is `server` (once connected
        # and after every reconnect): a close missed while it was away (a worker or hub restart
        # starts the hub under a new server id) is judged here by identity, never by time; raising
        # hands it again after a backoff


# The hub's disconnect event of every connection in Home Assistant's door account: a system-account
# event, which the hub configuration (central/fleet/node_bus_accounts.py) exports from the system
# account and imports into CENTRAL_ACCOUNT under the same subject.
DOOR_CLOSES_SUBJECT: Final = f"$SYS.ACCOUNT.{HOME_ASSISTANT_ACCOUNT}.DISCONNECT"


async def run_hub_session(url: str, *, version: str, state: CentralState, listened: ListenedStates,
                          methods: Mapping[str, MethodHandler], stop: asyncio.Event) -> None:
    """Central as a component on its hub, until `stop`: the one way Central serves Home Assistant's
    door, owning its client (Central imports no NATS type).

    Connects as CENTRAL_USER (HubUnavailable at once when the hub does not answer the first time;
    reconnects forever once connected). At every connect, and whenever either bucket is found absent
    (a hub restart starts empty), it declares `central_state_bucket(KeyTable(CENTRAL_STATE_TABLE))` and
    `home_assistant_states_bucket()` (create-if-absent), puts BIRTH_KEY (`CentralBirth(version)`),
    STATES_EPOCH_KEY (the states bucket's epoch) and every key of `state.values()`, and registers one
    `nats.micro` service named CENTRAL_COMPONENT whose endpoints are `methods` on subjects
    `central.method.<name>` (a handler's exception answers an error reply; each call answers once).
    Then, until `stop`: each return of `state.changed()` puts every key whose value differs from what
    this session last put in this epoch (content-keyed: an equal value is not put again); and Home
    Assistant's states are read from the latest value per entity (at every connect and every new
    epoch: all of them again) and followed, each batch handed to `listened.heard` before the reader's
    position moves past it. A value past its table size is refused before sending and logged. Each
    close of a door connection the hub announces (DOOR_CLOSES_SUBJECT) while this client is
    connected is handed to `listened.closed`, in order; and once connected and after every
    reconnect the hub's own server id (its INFO server_id; nats-py has no public accessor of it) is
    handed to `listened.hub_is`, so a close missed while Central's client was away on another hub
    server is still judged (one missed on the same server is not seen)."""
    reconnected = asyncio.Event()

    async def on_reconnect() -> None:
        reconnected.set()

    client = await _connect(url, CENTRAL_USER, reconnected_cb=on_reconnect)
    try:
        await _HubSession(client, version, state, listened, methods, reconnected).run(stop)
    finally:
        await _close(client)


HUB_API_VERSION: Final = "1.0.0"   # the version of Central's method service (nats.micro wants SemVer)
HEARD_BATCH: Final = 256           # Home Assistant's states read at once
_UNKNOWN_CALLER: Final = "unknown"


class _Absent(Exception):
    """A bucket of Central's account went absent or was created again (a hub restart starts empty)."""


class _HubSession:
    """One connected client's life as Central on its hub (`run_hub_session`)."""

    def __init__(self, client: Client, version: str, state: CentralState, listened: ListenedStates,
                 methods: Mapping[str, MethodHandler], reconnected: asyncio.Event) -> None:
        self._client = client
        self._reconnected = reconnected   # set by the client at each reconnect
        self._jetstream = client.jetstream()
        self._birth = encode_central_state(CENTRAL_BIRTH_KEY, CentralBirth(version=version))
        self._state = state
        self._listened = listened
        self._methods = dict(methods)
        self._put: dict[str, bytes] = {}   # what this session last put, in Central's state epoch `_epoch`
        self._epoch: str | None = None
        self._lock = asyncio.Lock()        # one put pass at a time: a change's and a new epoch's

    async def run(self, stop: asyncio.Event) -> None:
        service = await self._serve() if self._methods else None
        await self._client.subscribe(DOOR_CLOSES_SUBJECT, cb=self._door_closed)
        attached = asyncio.create_task(self._hub_attached())
        delay = _BACKOFF[0]
        try:
            while not stop.is_set():
                try:
                    states_epoch = await self._ensure()
                    delay = _BACKOFF[0]
                    await self._attached(stop, states_epoch)
                except (_Absent, StreamAbsent, NoStreamResponseError) as absent:
                    log.info("central on its hub: declare again: %r", absent)
                except (nats.errors.Error, asyncio.TimeoutError, OSError) as error:
                    log.info("central on its hub: %r", error)
                    await _pause(stop, delay)
                    delay = min(delay * 2, _BACKOFF[1])
        finally:
            attached.cancel()
            await asyncio.gather(attached, return_exceptions=True)
            if service is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(service.stop(), _REQUEST_SECONDS)

    async def _hub_attached(self) -> None:
        """The hub server this client is attached to (its INFO server_id), to `listened.hub_is` once
        connected and again after every reconnect (the event the client raises, never a timer)."""
        while True:
            self._reconnected.clear()
            await self._told(self._listened.hub_is, str(self._client._server_info.get("server_id", "")))
            await self._reconnected.wait()

    async def _serve(self) -> object:
        """The method service, registered once per client (nats-py restores its subscriptions at
        every reconnect)."""
        service = await nats.micro.add_service(self._client, config=ServiceConfig(
            name=CENTRAL_COMPONENT, version=HUB_API_VERSION))
        for name, handler in self._methods.items():
            await service.add_endpoint(name=name, subject=f"{CENTRAL_COMPONENT}.{METHOD_TOKEN}.{name}",
                                       handler=_endpoint(name, handler))
        return service

    async def _door_closed(self, message) -> None:
        """One disconnect event of the door's account: its connection, handed to `listened.closed`
        until it takes it (a failure is logged and the same close handed again after a backoff). An
        event that names no connection is logged and dropped."""
        try:
            event = json.loads(message.data)
            connection = GalleriaConnection(server=event["server"]["id"], client=event["client"]["id"])
        except (ValueError, TypeError, KeyError) as error:
            log.warning("central on its hub: a door close not read: %r", error)
            return
        await self._told(self._listened.closed, connection)

    @staticmethod
    async def _told[T](tell: Callable[[T], Awaitable[None]], what: T) -> None:
        """`tell(what)` until it takes it: a failure (a database away) is logged and the same is
        told again after a backoff, so none is lost."""
        delay = _BACKOFF[0]
        while True:
            try:
                await tell(what)
                return
            except Exception as error:
                log.warning("central on its hub: %r not taken: %r", what, error)
                await asyncio.sleep(delay)
                delay = min(delay * 2, _BACKOFF[1])

    async def _ensure(self) -> str:
        """Declare both buckets (create-if-absent); in a state epoch this session has not put into,
        put every key again. Answers the states bucket's epoch."""
        await declare(self._jetstream, central_state_bucket(KeyTable(CENTRAL_STATE_TABLE)))
        await declare(self._jetstream, home_assistant_states_bucket())
        try:
            state_epoch = epoch_of(await self._jetstream.stream_info(CENTRAL_STATE_STREAM))
            states_epoch = epoch_of(await self._jetstream.stream_info(HOME_ASSISTANT_STATES_STREAM))
        except NotFoundError:
            raise _Absent("gone once declared") from None
        async with self._lock:
            if state_epoch != self._epoch:
                self._put, self._epoch = {}, state_epoch
            await self._put_one(CENTRAL_BIRTH_KEY, self._birth)
            await self._put_one(STATES_EPOCH_KEY,
                                encode_central_state(STATES_EPOCH_KEY, StatesEpoch(epoch=states_epoch)))
        await self._put_values()
        return states_epoch

    async def _attached(self, stop: asyncio.Event, states_epoch: str) -> None:
        """Until `stop` or a bucket goes absent: put what changes, and follow Home Assistant's states."""
        tasks = [asyncio.create_task(self._putting()), asyncio.create_task(self._following(states_epoch)),
                 asyncio.create_task(stop.wait())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for task in done:
            task.result()

    async def _putting(self) -> None:
        while True:
            await self._state.changed()
            await self._put_values()

    async def _put_values(self) -> None:
        """Put each value of `state.values()` that differs from this session's last put of it. Values
        Central could not read now (its database away) are logged, and the next change tries again."""
        try:
            values = await self._state.values()
        except Exception as error:   # Central's own reads: the hub keeps the last values meanwhile
            log.warning("central on its hub: state not read: %r", error)
            return
        async with self._lock:
            for key, value in values.items():
                await self._put_one(key, value)

    async def _put_one(self, key: str, value: bytes) -> None:
        if self._put.get(key) == value:
            return
        largest = CENTRAL_STATE_TABLE.get(key)
        if largest is None or len(value) > largest:
            log.warning("central on its hub: %s refused before sending (%d bytes; table: %s)", key, len(value),
                        largest)
            return
        await self._jetstream.publish(CENTRAL_STATE_PREFIX + key, value, stream=CENTRAL_STATE_STREAM,
                                      timeout=_REQUEST_SECONDS)
        self._put[key] = value

    async def _following(self, states_epoch: str) -> None:
        """Home Assistant's states, latest per entity first and then as they come. A read from
        another epoch (the bucket created again under the reader) or an absent bucket ends this, so
        `_ensure` runs again and every state of the new epoch is read."""
        reader = CursorReader(self._client, HOME_ASSISTANT_STATES_STREAM, None, start=StartAt.LAST_PER_SUBJECT)
        try:
            while True:
                batch = await reader.read(HEARD_BATCH, timeout=DRAIN_TIMEOUT_SECONDS)
                reads = [item for item in batch.items if isinstance(item, Read)]
                if any(item.token.epoch != states_epoch for item in reads):
                    raise _Absent("a new states epoch")
                if reads:
                    await self._hand(states_epoch, tuple(_heard(item) for item in reads))
        finally:
            await reader.close()

    async def _hand(self, epoch: str, items: tuple[Heard, ...]) -> None:
        """`listened.heard` until it takes the batch: a failure (a database away) is logged and the
        same items are handed again after a backoff, so none is lost."""
        delay = _BACKOFF[0]
        while True:
            try:
                await self._listened.heard(epoch, items)
                return
            except Exception as error:
                log.warning("central on its hub: Home Assistant's states not taken: %r", error)
                await asyncio.sleep(delay)
                delay = min(delay * 2, _BACKOFF[1])


def _heard(item: Read) -> Heard:
    removed = bool((item.headers or {}).get(KV_OPERATION_HEADER))
    return Heard(item.subject[len(HOME_ASSISTANT_STATES_PREFIX):], None if removed else item.data)


def _endpoint(name: str, handler: MethodHandler):
    """One method's endpoint: the handler's answer, or an error reply when it raises (logged)."""
    async def answer(request) -> None:
        call = MethodCall(name, request.data, writer_of(request.headers) or _UNKNOWN_CALLER)
        try:
            reply = await handler(call)
        except Exception as error:
            log.exception("central on its hub: method %s", name)
            with contextlib.suppress(Exception):
                await request.respond_error("500", type(error).__name__)
            return
        await request.respond(reply)
    return answer
