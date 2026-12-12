"""The Player's statement and its Restart on the Node's bus (decision 0038; contracts/node_player.py),
over a real nats-server pair: the broker's real loop, judge, slot and session state the Player, and an
asker across the leaf (a fleet-pipe NodeLink, as Central's) restarts it. No Central code.

Only the app process is scripted (the recording driver: a test stops, freezes or ends the run) and the
loop's clock, so no window is waited out. The broker's one stop and one start are
tests/node/apps/test_app_restart.py's; the installed unit's stop step is tests/test_node_pid1.py's.
"""
from __future__ import annotations

import asyncio
import contextlib
import threading

import nats.errors
import pytest
from integration.bus_servers import (
    FileLinkStore,
    Projection,
    central,
    hub_server,
    local,
    node_server,
    until,
)
from nats.js.errors import NotFoundError
from node.apps.test_app_restart import cold, starts, stops
from node.test_node_probe_broker import BOOT, loop_for

from appliance.apps.broker_runner import PlayerStatement
from appliance.apps.bus import BusPlayerLine, apps_session
from appliance.apps.last_word import write_last_word
from appliance.apps.player_state import (
    ENDED_WINDOW_MS,
    UNANSWERED_WINDOW_MS,
    Answered,
    PlayerJudge,
    Unanswered,
)
from appliance.apps.probe import AppRunKey
from appliance.apps.restart import RestartAsks
from contracts.layers import PlayerNote, PlayerRestartOutcome, PlayerWord
from contracts.node_link import Pipe
from contracts.node_player import (
    APPS_LINE,
    PLAYER_RESTART_METHOD,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    PlayerRestart,
    PlayerState,
    decode_player_restart_answer,
    decode_player_state,
    encode_player_restart,
)
from contracts.since_clock import SinceClock
from nodeapi.hub import HubUnavailable, NodeLink
from nodeapi.node import rewrite_state

SERIAL = "serial-a"
ASKS = [f"0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e000{number}" for number in range(1, 6)]
RUN_1, RUN_2, RUN_3, RUN_4 = (f"{BOOT}.{epoch}" for epoch in range(1, 5))
ACCEPTED, DONE = PlayerRestartOutcome.ACCEPTED, PlayerRestartOutcome.ALREADY_DONE
BUSY = PlayerRestartOutcome.ANOTHER_IN_PROGRESS


class Broker:
    """The broker's loop on a Node's bus: its real session, statement and slot, the app scripted."""

    def __init__(self, tmp_path, monkeypatch, url: str, *, driver=None, broker=None) -> None:
        self.loop, _feed, _driver, _running, self.store = loop_for(tmp_path, monkeypatch)
        found = None if driver is None else AppRunKey.of(driver.running)
        if driver is None:
            broker, driver = cold()
        self.driver, self.loop.broker, self.loop.driver = driver, broker, driver
        self.loop.record = broker.journal.current()
        self.loop.asks = RestartAsks(self.loop.record.restart, boot=str(BOOT))
        self.session = apps_session("digest", self.loop.asks, url=url)
        clock = SinceClock(running_ms=lambda: self.loop.now, wall_ms=lambda: self.loop.now)
        judge = PlayerJudge(boot=BOOT, version="1.0", found=found, restart=self.loop.record.restart, clock=clock)
        self.loop.player = PlayerStatement(judge, BusPlayerLine(self.session).state, lambda kept: None,
                                           lambda: self.loop.now)
        self.session.start()

    @property
    def run(self) -> AppRunKey:
        return AppRunKey.of(self.driver.running)

    def turn(self, *heard, after_ms: int = 0) -> None:
        """One turn `after_ms` later, the probe thread having heard `heard`."""
        self.loop.now += after_ms
        for fact in heard:
            self.loop.heard.put(fact)
        self.loop.turn()

    def stop(self) -> None:
        self.session.stop()
        self.loop.probes.close()
        self.store.close()


async def stated(node) -> PlayerState | None:
    """The Player's statement as the bus holds it now; None when it holds none."""
    try:
        program = await local(node)
    except (OSError, nats.errors.Error, asyncio.TimeoutError):
        return None
    try:
        bucket = await program.jetstream().key_value(f"state_{APPS_LINE}")
        return decode_player_state((await bucket.get(PLAYER_STATE_KEY)).value)
    except (NotFoundError, nats.errors.Error):
        return None
    finally:
        await program.close()


async def reads(node, word: PlayerWord, run: str | None) -> PlayerState:
    """The statement once it says `word` of `run`."""
    async def said():
        player = await stated(node)
        return player if player is not None and (player.state, player.run) == (word, run) else None
    return await until(said, 10, f"the Player states {word.value} {run}")


async def history(node) -> list[tuple]:
    """Every record of the Player so far: (word, run, the restart's step, its new run)."""
    program = await local(node)
    try:
        subscription = await program.jetstream().subscribe(f"{APPS_LINE}.{PLAYER_STATE_RECORD}", ordered_consumer=True)
        records = []
        with contextlib.suppress(nats.errors.TimeoutError):
            while True:
                said = decode_player_state((await subscription.next_msg(timeout=1)).data)
                last = said.last_restart
                records.append((said.state.value, said.run, *((None, None) if last is None else (
                    last.step.value, last.new_run))))
        return records
    finally:
        await program.close()


def test_a_restart_asked_across_the_leaf_is_one_new_run_and_every_step_is_a_record(tmp_path, monkeypatch):
    """Acceptance 2 to 5 of the slice: asked while running, delivered twice, late, for no run, and of a
    frozen Player. Mutation probe: judge the run alone, never the request id -> the ask delivered
    twice is `another_in_progress`."""
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    broker = Broker(tmp_path, monkeypatch, node.client_url)

    async def run():
        client = await central(hub, SERIAL)
        try:
            store = FileLinkStore(tmp_path / "link.jsonl")
            link = NodeLink(client, Pipe.FLEET, store, Projection())

            async def ask(request_id: str, run: str | None) -> PlayerRestartOutcome:
                reply = await link.call(APPS_LINE, PLAYER_RESTART_METHOD, encode_player_restart(
                    PlayerRestart(request_id=request_id, boot=str(BOOT), run=run)), timeout=1)
                return decode_player_restart_answer(reply).outcome

            async def answered():
                with contextlib.suppress(HubUnavailable):
                    return await ask(ASKS[0], RUN_1)

            broker.turn(Answered(broker.run))
            await reads(node, PlayerWord.RUNNING, RUN_1)
            # 2, 3: one restart for an ask delivered twice and a second person's, and its steps in order.
            assert await until(answered, 20, "the broker answers restart across the leaf") is ACCEPTED
            assert (await ask(ASKS[0], RUN_1), await ask(ASKS[1], RUN_1)) == (DONE, BUSY)
            await link.call(APPS_LINE, PLAYER_RESTART_METHOD, b'{"why":"no request"}', timeout=1)
            assert {"component": "apps", "method": "restart", "outcome": "error 500"} in store.actions("call")
            broker.turn()
            assert (stops(broker.driver), starts(broker.driver)) == (1, 1)
            broker.driver.running = None
            broker.turn()
            broker.turn(Answered(broker.run))
            await reads(node, PlayerWord.RUNNING, RUN_2)
            assert await ask(ASKS[1], RUN_1) is DONE                  # late: it names the run that is gone
            assert await ask(ASKS[1], None) is DONE                   # 4: "none is running", and one is
            broker.turn()
            assert (stops(broker.driver), starts(broker.driver)) == (1, 2)
            # 5: frozen, then thawed: still Not responding, until a person restarts it.
            broker.turn(Unanswered(broker.run))
            broker.turn(after_ms=UNANSWERED_WINDOW_MS)
            await reads(node, PlayerWord.NOT_RESPONDING, RUN_2)
            broker.turn(Answered(broker.run))
            broker.turn(Answered(broker.run), after_ms=60_000)
            assert await ask(ASKS[2], RUN_2) is ACCEPTED
            broker.turn()
            broker.driver.running = None
            broker.turn()
            broker.turn(Answered(broker.run))
            await reads(node, PlayerWord.RUNNING, RUN_3)
            # 4: it ended by itself; nothing starts it but an ask for no run.
            broker.driver.running = None
            broker.turn()
            broker.turn(after_ms=ENDED_WINDOW_MS)
            await reads(node, PlayerWord.STOPPED, None)
            assert starts(broker.driver) == 3 and await ask(ASKS[3], None) is ACCEPTED
            broker.turn()
            broker.turn()
            await reads(node, PlayerWord.STARTING_UP, RUN_4)
            assert starts(broker.driver) == 4
            assert await history(node) == [
                ("starting_up", None, None, None), ("running", RUN_1, None, None),
                ("starting_up", None, "stopped", None), ("starting_up", RUN_2, "started", RUN_2),
                ("running", RUN_2, "started", RUN_2), ("not_responding", RUN_2, "started", RUN_2),
                ("starting_up", None, "stopped", None), ("starting_up", RUN_3, "started", RUN_3),
                ("running", RUN_3, "started", RUN_3), ("stopped", None, "started", RUN_3),
                ("starting_up", None, "stopped", None), ("starting_up", RUN_4, "started", RUN_4)]
        finally:
            await client.close()

    hub.start()
    node.start()
    try:
        asyncio.run(run())
    finally:
        broker.stop()
        node.stop()
        hub.stop()


def test_the_stop_step_leaves_cant_tell_and_the_next_broker_goes_on_with_the_run(tmp_path, monkeypatch):
    """Acceptance 6: with the broker gone nobody speaks for the Player; the next one finds its run,
    starts nothing, and says Running at its next answer."""
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))   # its hub is never started
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    first = Broker(tmp_path / "one", monkeypatch, node.client_url)
    node.start()
    again = None
    try:
        first.loop.player.judge.turn(launched=first.run, current=first.run, record=first.loop.record, now_ms=0)
        first.loop.player.judge.descriptors(first.run, 1000, 1024, 0)
        first.turn(Answered(first.run))
        before = asyncio.run(reads(node, PlayerWord.RUNNING, RUN_1))
        assert before.notes == (PlayerNote.LOW_ON_OPEN_FILES,)
        first.stop()
        assert write_last_word(url=node.client_url) is True
        assert asyncio.run(stated(node)) == before.model_copy(update={"state": PlayerWord.CANT_TELL, "notes": ()})

        again = Broker(tmp_path / "two", monkeypatch, node.client_url, driver=first.driver, broker=first.loop.broker)
        again.turn()
        assert asyncio.run(reads(node, PlayerWord.CANT_TELL, RUN_1)).version == before.version
        again.turn(Answered(again.run))
        asyncio.run(reads(node, PlayerWord.RUNNING, RUN_1))
        assert (stops(again.driver), starts(again.driver)) == (0, 1)
    finally:
        if again is not None:
            again.stop()
        node.stop()


def test_a_bus_that_started_empty_is_told_what_the_player_is_in_now(tmp_path, monkeypatch):
    """Acceptance 7's bus half: the Player died while the bus was down; the bus back says Stopped."""
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))
    node.start()
    broker = Broker(tmp_path, monkeypatch, node.client_url)
    try:
        broker.turn(Answered(broker.run))
        asyncio.run(reads(node, PlayerWord.RUNNING, RUN_1))
        node.crash()
        broker.driver.running = None
        broker.turn()
        broker.turn(after_ms=ENDED_WINDOW_MS)
        node.start()
        asyncio.run(reads(node, PlayerWord.STOPPED, None))
    finally:
        broker.stop()
        node.stop()


def test_a_rewrite_never_wins_over_a_writer_that_is_back(tmp_path, monkeypatch):
    """`rewrite_state` puts only at the revision it read. Mutation probe: publish without the expected
    sequence -> the new broker's Running is overwritten. It declares nothing: with no line yet, no
    key, or a refused value, False and the bus as it was."""
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))
    node.start()
    broker = None

    def rewrite(change, key=PLAYER_STATE_KEY) -> bool:
        return rewrite_state(APPS_LINE, key, change, url=node.client_url, timeout=5)

    async def streams() -> list[str]:
        program = await local(node)
        try:
            return [info.config.name for info in await program.jetstream().streams_info()]
        finally:
            await program.close()
    try:
        assert rewrite(lambda raw: pytest.fail("nothing to change")) is False and asyncio.run(streams()) == []
        broker = Broker(tmp_path, monkeypatch, node.client_url)
        broker.turn()
        asyncio.run(reads(node, PlayerWord.STARTING_UP, RUN_1))
        assert rewrite(lambda raw: pytest.fail("no such key"), key="nothing") is False
        assert rewrite(lambda raw: None) is False
        was = asyncio.run(stated(node))

        def slow(raw: bytes) -> bytes:
            """The broker is back between the read and the write."""
            broker.turn(Answered(broker.run))
            back = threading.Thread(target=lambda: asyncio.run(reads(node, PlayerWord.RUNNING, RUN_1)))
            back.start()
            back.join()
            return raw
        assert was.state is PlayerWord.STARTING_UP and rewrite(slow) is False
        assert asyncio.run(stated(node)).state is PlayerWord.RUNNING
    finally:
        if broker is not None:
            broker.stop()
        node.stop()
