"""The broker runs before the Player's software is prepared (decision 0038): the real `BrokerLoop` over the
real `AppEffectBroker` reads the stage records as they are written, states the Player meanwhile, and makes
the boot's one cold start once the Node's start is done (acceptance 2 and 3)."""
from __future__ import annotations

from uuid import uuid4

import pytest
from node.test_node_linux_adapters import store as boot_store
from node.test_node_probe_broker import BOOT, loop_for
from support.node_doubles import RecordingAppDriver
from test_node_boot import environment

from appliance.apps.broker import AppEffectBroker, ColdStart
from appliance.apps.lifecycle_storage import FileEffectJournal
from appliance.kernel.boot_stage import run_stage, write_stage
from appliance.kernel.node_start import NodeStart
from contracts.layers import PlayerRestartOutcome, PlayerStopped, PlayerWord
from contracts.node_host_facts import BootStageV2
from contracts.node_player import PlayerRestart


@pytest.fixture
def booting(tmp_path, monkeypatch):
    """A loop whose Node has done its handoff and storage and is downloading; `units` is PID1's list."""
    loop, _feed, _driver, _running, store = loop_for(tmp_path, monkeypatch)
    command = ColdStart(uuid4(), BOOT, uuid4(), environment("a"))
    loop.driver = driver = RecordingAppDriver()
    journal = FileEffectJournal(boot_store(tmp_path / "journal", BOOT))
    loop.broker = AppEffectBroker(boot_id=BOOT, offer_id=command.offer_id, authorized_environment=command.environment,
                                  journal=journal, driver=driver)
    stages, loop.units = tmp_path / "stages", ((), 0)
    stages.mkdir()
    loop.command = command
    loop.start = NodeStart(units_every_s=0, directory=stages, units=lambda: loop.units)
    for stage in ("handoff", "storage"):
        run_stage(stage, lambda: None, directory=stages)
    write_stage(BootStageV2("prepare", "running", None, None, None), directory=stages)
    yield loop, driver, stages
    loop.probes.close()
    store.close()


def starts(driver) -> int:
    return driver.calls.count("start_simulated_process")


def restart(loop) -> PlayerRestartOutcome:
    return loop.asks.ask(PlayerRestart(request_id=str(uuid4()), boot=str(BOOT), run=None))


def test_during_the_download_it_is_starting_up_and_then_it_is_started_once(booting):
    """Mutation probe: cold-start before the start is DONE -> a start is recorded during the download."""
    loop, driver, stages = booting
    for _ in range(5):
        loop.turn()
    assert starts(driver) == 0 and [stated.state for stated in loop.said] == [PlayerWord.STARTING_UP]
    assert loop.said[-1].run is None and restart(loop) is PlayerRestartOutcome.PLAYER_NOT_PREPARED
    run_stage("prepare", lambda: None, directory=stages)
    for _ in range(5):
        loop.turn()
    assert starts(driver) == 1 and loop.record.phase == "running"
    assert loop.said[-1].state is PlayerWord.STARTING_UP and loop.said[-1].run is not None


@pytest.mark.parametrize("died", [False, True], ids=["its record says so", "killed before its record"])
def test_a_failed_preparation_is_stopped_not_prepared_and_one_made_good_by_hand_starts_it(booting, died):
    loop, driver, stages = booting
    if died:
        loop.units = (("photo-wall-node-prepare.service",), 0)
    else:
        write_stage(BootStageV2("prepare", "refused", "node_storage_capacity", 900, 400), directory=stages)
    for _ in range(5):
        loop.turn()
    assert starts(driver) == 0
    assert [(stated.state, stated.why_stopped) for stated in loop.said[1:]] == [
        (PlayerWord.STOPPED, PlayerStopped.NOT_PREPARED)]
    assert restart(loop) is PlayerRestartOutcome.PLAYER_NOT_PREPARED
    run_stage("prepare", lambda: None, directory=stages)
    loop.turn()
    assert starts(driver) == 1 and loop.said[-1].state is PlayerWord.STARTING_UP
