"""A Reboot between the bus and HostCore's loop (appliance/host/reboot.py, decision 0038): one ask delivered
twice reboots once, one naming another boot reboots nothing, and the effect is the loop's alone. The method
on a real bus is tests/integration/test_node_bus_host.py's."""
from __future__ import annotations

import pytest

from appliance.host.host_runner import begin_reboot
from appliance.host.reboot import RebootAsks
from contracts.layers import NodeRebootOutcome
from contracts.node_state import NodeReboot

BOOT, OTHER = "6f1c2a5e-0d3b-4f0e-9a51-2b7c8d9e0f10", "0f1c2a5e-0d3b-4f0e-9a51-2b7c8d9e0f10"


def ask(name: str, boot: str = BOOT) -> NodeReboot:
    return NodeReboot(request_id=name, boot=boot, reason="console/2026-12-10")


class Driver:
    def __init__(self, answer) -> None:
        self.answer, self.calls = answer, 0

    def initiate(self) -> bool:
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_one_ask_delivered_twice_reboots_once_and_another_is_told_one_is_under_way():
    asks, driver = RebootAsks(boot=BOOT), Driver(True)
    assert asks.ask(ask("a")) is NodeRebootOutcome.ACCEPTED and driver.calls == 0   # the effect is the loop's
    assert asks.ask(ask("a")) is NodeRebootOutcome.ALREADY_DONE
    assert asks.ask(ask("b")) is NodeRebootOutcome.ALREADY_REBOOTING
    for _ in range(3):
        begin_reboot(asks, driver)
    assert driver.calls == 1 and asks.ask(ask("b")) is NodeRebootOutcome.ALREADY_REBOOTING


def test_an_ask_that_names_another_boot_reboots_nothing():
    """Mutation probe: do not judge the boot -> a late ask reboots a Node that already did."""
    asks, driver = RebootAsks(boot=BOOT), Driver(True)
    assert asks.ask(ask("a", OTHER)) is NodeRebootOutcome.ALREADY_DONE
    begin_reboot(asks, driver)
    assert driver.calls == 0 and asks.ask(ask("a")) is NodeRebootOutcome.ACCEPTED   # it was never served


@pytest.mark.parametrize("answer", [False, OSError("systemctl")], ids=["refused", "raised"])
def test_a_reboot_that_could_not_be_begun_is_never_tried_again_on_this_boot(answer):
    """The order of judging: a request id, the boot, one under way, then this. Mutation probe: judge the
    failure first -> the ask that failed reads reboot_not_possible, not already_done."""
    asks, driver = RebootAsks(boot=BOOT), Driver(answer)
    asks.ask(ask("a"))
    begin_reboot(asks, driver)
    assert asks.ask(ask("a")) is NodeRebootOutcome.ALREADY_DONE
    assert asks.ask(ask("b", OTHER)) is NodeRebootOutcome.ALREADY_DONE
    assert asks.ask(ask("b")) is NodeRebootOutcome.REBOOT_NOT_POSSIBLE
    begin_reboot(asks, driver)
    assert driver.calls == 1
