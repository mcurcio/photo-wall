"""Central's NodeLink supervisors record a Node's bus in PostgreSQL (E3d S1; E3b design §4 rules 1 and
3, §7.4, §9.1, §9.3, §9.5, §11 rows "Central crash mid-drain", "Rolling Central deploy", "Event buffer
full while Central is away", "Bus crash").

A real hub on Fleet's generated configuration, a real Node bus on the shipped configuration, and two
real Node sessions: `display` (fleet pipe: records, state, desired) and `content` (show pipe:
observations, state). Central's two supervisors (`NodeLinks`, one per pipe, over `PgLinkStores`)
track the Node's serial. 1: every event and state change is recorded once and in order, the
projection's document reaches the Node with Central's own token recorded, and each pipe's cursors
name only its own streams. 2: the links stop (records kept); the Node's event buffer drops its
oldest; the links come back and record one counted gap row and the rest. 3: a second worker's
supervisors overlap the first (a rolling deploy): every event is recorded once, nobody fails. 4:
the bus is killed (kill -9) and starts empty: one "unknown" gap row per stream that had a cursor,
then the new epoch's events, births and document, and no state of the ended bus is kept (decision
0038). A pipe is marked reached once its link has read the bus, an idle Node costs no further write
(decision 0033), and a worker that stops beside another leaves the mark.

Mutation probes: skip the drop in `PgLinkStore.reached` -> the ended bus's states stay, fails; take the
mark back when a link is asked to stop -> a rolling deploy leaves an idle Node unreached, fails.
"""
from __future__ import annotations

import asyncio
import json
import urllib.request
from collections.abc import Sequence

from integration.bus_servers import (
    BusServer,
    Projection,
    hub_server,
    leaf_connections,
    line_slices,
    local,
    node_server,
    until,
)
from nats.js.errors import NotFoundError
from support.devices import seed_device

from central.content_catalog.catalog import device_id_for_serial
from central.db import Database
from central.infra.node_link_store import PgLinkStores
from central.infra.node_links import NodeLinks
from contracts.node_link import Pipe, account_id, central_user
from contracts.time import ManualClock
from nodeapi.epoch import epoch_of
from nodeapi.node import NodeSession, Release

SERIAL = "serial-links"
DEVICE_ID = device_id_for_serial(SERIAL)
DISPLAY = Release("1.0.0", "sha256:display-release", {"display": 1})
CONTENT = Release("1.0.0", "sha256:content-release", {"content": 1})
RECORDS = "RECORD_display"
DISPLAY_STATE = "KV_state_display"
DESIRED = "KV_desired_display"
OBSERVATIONS = "OBSERVATION_content"
CONTENT_STATE = "KV_state_content"
FLEET_STREAMS = {RECORDS, DISPLAY_STATE}
SHOW_STREAMS = {OBSERVATIONS, CONTENT_STATE}
SECONDS = 30


class _Worker:
    """One Central worker's bus side: the fleet and show supervisors over one Database."""

    def __init__(self, db: Database, hub: BusServer, projection: Projection) -> None:
        stores = PgLinkStores(db)
        self.supervisors = [NodeLinks(pipe, hub.client_url, stores, projection) for pipe in (Pipe.FLEET, Pipe.SHOW)]
        self.stop = asyncio.Event()
        self.running = [asyncio.create_task(supervisor.run(self.stop)) for supervisor in self.supervisors]

    async def track(self, serials: Sequence[str]) -> None:
        await asyncio.gather(*(supervisor.track(serials) for supervisor in self.supervisors))

    async def close(self) -> None:
        """Stop both supervisors; raises what either raised."""
        self.stop.set()
        await asyncio.wait_for(asyncio.gather(*self.running), SECONDS)


async def _rows(db: Database, sql: str, params: Sequence[object] = ()) -> list[dict]:
    def run() -> list[dict]:
        with db.transaction() as conn:
            return conn.execute(sql, params).fetchall()
    return await asyncio.to_thread(run)


async def _records(db: Database, stream: str, epoch: str | None = None) -> list[dict]:
    """The stream's recorded rows, by (epoch, seq); one epoch's when named. An event stream's are its
    `events` records; a state bucket's are its newest value per key (`node_states`)."""
    table = ("SELECT epoch, seq, subject, NULL AS message_id, data FROM node_states" if stream.startswith("KV_")
             else "SELECT epoch, seq, subject, message_id, data FROM events WHERE kind='record' AND")
    where = " WHERE" if stream.startswith("KV_") else ""
    rows = await _rows(db, f"{table}{where} device_id=%s AND stream=%s ORDER BY epoch, seq", (DEVICE_ID, stream))
    return [{**row, "data": bytes(row["data"])} for row in rows if epoch is None or row["epoch"] == epoch]


async def _gaps(db: Database) -> list[tuple]:
    rows = await _rows(db, "SELECT stream, epoch, seq AS after_seq, (body->>'lost')::bigint AS lost FROM events "
                           "WHERE kind='gap' AND device_id=%s ORDER BY stream, epoch, seq", (DEVICE_ID,))
    return [(row["stream"], row["epoch"], row["after_seq"], row["lost"]) for row in rows]


async def _cursors(db: Database) -> dict[str, dict[str, tuple[str, int]]]:
    """pipe -> stream -> (epoch, seq), as each pipe's own link store answers them (S2c #4: a pipe's
    cursors never reach the other's reconcile)."""
    stores = PgLinkStores(db)
    cursors: dict[str, dict[str, tuple[str, int]]] = {}
    for pipe in (Pipe.FLEET, Pipe.SHOW):
        for stream, token in (await stores.store(SERIAL, pipe).cursors()).items():
            cursors.setdefault(pipe.value, {})[stream] = (token.epoch, token.seq)
    return cursors


async def _born(db: Database, stream: str, epoch: str) -> bool:
    key = "$KV." + stream.removeprefix("KV_") + ".birth"
    return any(row["subject"] == key for row in await _records(db, stream, epoch))


async def _epoch(node_client, stream: str) -> str | None:
    try:
        return epoch_of(await node_client.jetstream().stream_info(stream))
    except NotFoundError:
        return None


async def _document_on_node(db: Database, node_client, value: bytes) -> str | None:
    """The desired bucket's epoch once the Node holds `value` for `show` and Central's own-token row
    names that very message."""
    try:
        message = await node_client.jetstream().get_last_msg(DESIRED, "$KV.desired_display.show")
    except NotFoundError:
        return None
    epoch = await _epoch(node_client, DESIRED)
    own = (await PgLinkStores(db).store(SERIAL, Pipe.FLEET).own_tokens(DESIRED)).get("show")
    if message.data != value or own is None or tuple(own[1]) != (epoch, message.seq):
        return None
    return epoch


async def _reached(db: Database) -> set[str]:
    rows = await _rows(db, "SELECT reached_pipes FROM node_links WHERE device_id=%s", (DEVICE_ID,))
    return set(rows[0]["reached_pipes"]) if rows else set()


async def _reached_both(db: Database) -> bool:
    return await _reached(db) == {"fleet", "show"}


async def _versions(db: Database) -> list[dict]:
    """Every row a link writes about the Node, with its version: equal before and after, no write."""
    return [*await _rows(db, "SELECT xmin::text AS version FROM node_links WHERE device_id=%s", (DEVICE_ID,)),
            *await _rows(db, "SELECT subject, xmin::text AS version FROM node_states WHERE device_id=%s"
                             " ORDER BY subject", (DEVICE_ID,))]


def _central_connections(hub: BusServer) -> int:
    """Central's clients in the Node's hub account, from the hub's /connz."""
    with urllib.request.urlopen(f"{hub.monitor_url}/connz?auth=1&limit=1024", timeout=2) as response:
        connections = json.load(response).get("connections") or []
    return sum(1 for connection in connections if connection.get("authorized_user") == central_user(SERIAL))


def test_central_records_every_node_fact_once(database, tmp_path):
    with database.transaction() as conn:
        seed_device(conn, DEVICE_ID, SERIAL)
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    slices = line_slices()
    display = NodeSession("display", slices["display"], DISPLAY, url=node.client_url)
    content = NodeSession("content", slices["content"], CONTENT, url=node.client_url)
    projection = Projection()
    projection.streams[DESIRED] = {"show": b"show-1"}
    hub.start()
    node.start()

    async def linked() -> None:
        async def check():
            return account_id(SERIAL) in leaf_connections(hub)
        await until(check, 15, "the Node's leaf links")

    async def run() -> None:
        await linked()
        node_client = await local(node)
        worker = _Worker(database, hub, projection)
        second = second_db = None
        try:
            display.start()
            content.start()
            await worker.track([SERIAL])

            # 1. Steady, pipes apart.
            shown = [f"shown-{index:03}".encode() for index in range(50)]
            for body in shown:
                display.events.emit("record.shown", body, schema_major=1)
            display.state.put("state0", b"on")
            seen = [f"seen-{index:03}".encode() for index in range(20)]
            for body in seen:
                content.events.emit("observation.seen", body, schema_major=1)

            async def steady():
                epoch = await _epoch(node_client, RECORDS)
                state_epoch = await _epoch(node_client, DISPLAY_STATE)
                content_epoch = await _epoch(node_client, CONTENT_STATE)
                if None in (epoch, state_epoch, content_epoch):
                    return None
                records = await _records(database, RECORDS)
                state = await _records(database, DISPLAY_STATE)
                done = ([row["data"] for row in records] == shown
                        and [row["data"] for row in await _records(database, OBSERVATIONS)] == seen
                        and await _born(database, DISPLAY_STATE, state_epoch)
                        and await _born(database, CONTENT_STATE, content_epoch)
                        and any(row["subject"].endswith(".state0") and row["data"] == b"on" for row in state)
                        and await _document_on_node(database, node_client, b"show-1") is not None
                        and {pipe: set(streams) for pipe, streams in (await _cursors(database)).items()}
                        == {"fleet": FLEET_STREAMS, "show": SHOW_STREAMS})
                return epoch if done else None
            epoch = await until(steady, SECONDS, "both pipes record the display and content lines")
            desired_epoch = await _epoch(node_client, DESIRED)
            records = await _records(database, RECORDS)
            assert {row["epoch"] for row in records} == {epoch}
            assert [row["seq"] for row in records] == sorted(row["seq"] for row in records)
            ids = [row["message_id"] for row in records]
            assert None not in ids and len(set(ids)) == len(ids) == 50
            assert await _gaps(database) == []
            await until(lambda: _reached_both(database), SECONDS, "both pipes are reached")
            idle = await _versions(database)
            await asyncio.sleep(3)                        # past several looks of each link
            assert await _versions(database) == idle, "an idle Node was written"

            # 2. Away and overflow: the links stop and the records stay; the buffer drops its oldest.
            await worker.track([])
            total = "SELECT count(*) AS n FROM events WHERE kind='record' AND device_id=%s"
            held = (await _rows(database, total, (DEVICE_ID,)))[0]["n"]
            last = max(row["seq"] for row in await _records(database, RECORDS, epoch))
            gaps = await _gaps(database)
            count = slices["display"].buffers[0].max_bytes // 1024 + 200
            away = [f"away-{index:05}".encode().ljust(1024, b".") for index in range(count)]
            for body in away:
                display.events.emit("record.shown", body, schema_major=1)

            async def published():
                state = (await node_client.jetstream().stream_info(RECORDS)).state
                return state if state.last_seq == last + count else None
            state = await until(published, SECONDS, "the session publishes every event")
            dropped = state.first_seq - last - 1
            assert dropped > 0 and state.messages == count - dropped
            assert (await _rows(database, total, (DEVICE_ID,)))[0]["n"] == held, "a stopped link recorded"

            await worker.track([SERIAL])

            async def caught_up():
                rows = await _records(database, RECORDS, epoch)
                return rows if rows[-1]["seq"] == state.last_seq else None
            rows = await until(caught_up, SECONDS, "the links come back and drain the rest")
            assert [gap for gap in await _gaps(database) if gap not in gaps] == [(RECORDS, epoch, last, dropped)]
            assert [row["data"] for row in rows if row["seq"] > last] == away[dropped:]
            assert [row["seq"] for row in rows if row["seq"] > last] == list(range(state.first_seq, state.last_seq + 1))
            ids = [row["message_id"] for row in rows]
            assert None not in ids and len(set(ids)) == len(ids)

            # 3. Two workers overlap (rolling deploy): each event is recorded once.
            second_db = Database(database.dsn, application_name="photo-wall-test")
            second = _Worker(second_db, hub, projection)
            await second.track([SERIAL])

            async def both_linked():
                return _central_connections(hub) == 4
            await until(both_linked, SECONDS, "both workers' fleet and show links connect")
            overlap = [f"overlap-{index:03}".encode() for index in range(100)]
            for body in overlap:
                display.events.emit("record.shown", body, schema_major=1)

            async def overlapped():
                rows = await _records(database, RECORDS, epoch)
                return rows if [row["data"] for row in rows[-100:]] == overlap else None
            rows = await until(overlapped, SECONDS, "the overlapping workers record the events")
            assert len({row["data"] for row in rows}) == len(rows)
            assert len({row["message_id"] for row in rows}) == len(rows)
            await second.track([])
            await second.close()
            assert not any(task.done() for task in worker.running)
            assert await _reached_both(database), "the stopping worker took the mark of a Node another reads"

            # 4. Bus kill -9 and restart: the store starts empty in new epochs.
            before = await _cursors(database)
            assert {pipe: set(streams) for pipe, streams in before.items()} == {"fleet": FLEET_STREAMS,
                                                                                "show": SHOW_STREAMS}
            ended = {(stream, cursor[0]) for streams in before.values() for stream, cursor in streams.items()}
            await node_client.close()
            node.crash()
            node.start()
            await linked()
            node_client = await local(node)
            after = [f"after-{index:03}".encode() for index in range(10)]
            for body in after:
                display.events.emit("record.shown", body, schema_major=1)

            async def restarted():
                epochs = {stream: await _epoch(node_client, stream)
                          for stream in (RECORDS, DISPLAY_STATE, CONTENT_STATE)}
                if None in epochs.values() or epochs[RECORDS] == epoch:
                    return None
                done = ([row["data"] for row in await _records(database, RECORDS, epochs[RECORDS])] == after
                        and await _born(database, DISPLAY_STATE, epochs[DISPLAY_STATE])
                        and await _born(database, CONTENT_STATE, epochs[CONTENT_STATE])
                        and {(gap[0], gap[1]) for gap in await _gaps(database) if gap[3] is None} == ended)
                desired = await _document_on_node(database, node_client, b"show-1")
                return epochs if done and desired is not None and desired != desired_epoch else None
            await until(restarted, SECONDS, "the links record the new epochs and the document is back")
            unknown = [gap for gap in await _gaps(database) if gap[3] is None]
            assert sorted((gap[0], gap[1]) for gap in unknown) == sorted(ended)
            assert {stream: cursor[1] for streams in before.values() for stream, cursor in streams.items()} == {
                stream: after_seq for stream, _, after_seq, _ in unknown}
            assert not any(task.done() for task in worker.running)
            await until(lambda: _reached_both(database), SECONDS, "both pipes are reached again")
            kept = {row["epoch"] for row in await _rows(
                database, "SELECT DISTINCT epoch FROM node_states WHERE device_id=%s", (DEVICE_ID,))}
            assert kept and not kept & {epoch for _, epoch in ended}, "a state of the ended bus is kept"
        finally:
            for session in (display, content):
                await asyncio.to_thread(session.stop)
            if second is not None and not second.stop.is_set():
                await second.close()
            await worker.close()
            await node_client.close()
            if second_db is not None:
                second_db.close()

    try:
        asyncio.run(run())
    finally:
        display.stop()
        content.stop()
        node.stop()
        hub.stop()


async def _last_heard(db: Database) -> float | None:
    rows = await _rows(db, "SELECT last_heard_at FROM node_links WHERE device_id=%s", (DEVICE_ID,))
    return rows[0]["last_heard_at"] if rows else None


def test_last_heard_is_the_last_answered_read(database, tmp_path):
    """A Node's last heard is Central's time of the last read its bus answered, told when the link loses
    it, never the time of the loss (the bench: a quiet Node read "last heard" hours before it went).
    Central's clock reads 100 while the Node answers and 200 once it is stopped (SIGSTOP: a powered-off
    Pi sends nothing); the link loses it seconds later, at 200.

    Mutation probe: pass `clock.utc()` at the unreach instead of the last read's time -> 200, fails."""
    with database.transaction() as conn:
        seed_device(conn, DEVICE_ID, SERIAL)
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    display = NodeSession("display", line_slices()["display"], DISPLAY, url=node.client_url)
    clock = ManualClock(100.0)
    hub.start()
    node.start()

    async def run() -> None:
        links = NodeLinks(Pipe.FLEET, hub.client_url, PgLinkStores(database), Projection(), clock=clock)
        stop = asyncio.Event()
        running = asyncio.create_task(links.run(stop))
        try:
            display.start()
            await links.track([SERIAL])

            async def fleet_reached():
                return "fleet" in await _reached(database)
            await until(fleet_reached, SECONDS, "the fleet pipe is reached")
            await asyncio.sleep(2.5)                      # past a drain and a look: reads answered at 100
            assert await _last_heard(database) is None     # never written per read
            node.pause()
            try:
                await asyncio.sleep(.3)                   # a reply already on its way lands at 100
                clock.advance(100.0)

                async def lost():
                    heard = await _last_heard(database)
                    return heard if "fleet" not in await _reached(database) and heard is not None else None
                assert await until(lost, SECONDS, "the link loses the stopped Node") == 100.0
            finally:
                node.resume()
        finally:
            stop.set()
            await asyncio.wait_for(running, SECONDS)
            await asyncio.to_thread(display.stop)

    try:
        asyncio.run(run())
    finally:
        display.stop()
        node.stop()
        hub.stop()


def test_unreach_without_a_read_keeps_last_heard(database):
    """A link that read nothing before it lost the Node (it started, or failed its first reconcile) keeps
    the last heard Central has; an older time never replaces a newer one (the other pipe's link told it);
    an unreach that changes nothing writes nothing (decision 0033).

    Mutation probe: write `last_heard` as given, without GREATEST/COALESCE -> None, fails."""
    with database.transaction() as conn:
        seed_device(conn, DEVICE_ID, SERIAL)
    fleet = PgLinkStores(database).store(SERIAL, Pipe.FLEET)

    async def run() -> None:
        await fleet.reached({})
        await fleet.unreached(100.0)
        assert (await _last_heard(database), await _reached(database)) == (100.0, set())
        await fleet.reached({})
        await fleet.unreached(None)
        assert (await _last_heard(database), await _reached(database)) == (100.0, set())
        before = await _versions(database)
        await fleet.unreached(None)
        await fleet.unreached(50.0)
        await fleet.unreached(100.0)
        assert await _versions(database) == before, "an unreach that changed nothing was written"
        assert await _last_heard(database) == 100.0
        await fleet.unreached(150.0)
        assert await _last_heard(database) == 150.0

    asyncio.run(run())
