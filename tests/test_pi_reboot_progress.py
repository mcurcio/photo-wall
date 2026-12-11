"""The one rule of a reboot's progress (central/fleet/pi_reboot.py `reboot_progress`, decision 0038), pure: an
ask, its outcome and what the Node stated since. The routes and the worker are tests/test_operator_reboot.py's."""
from __future__ import annotations

import pytest

from central.fleet.link_asks import Ask
from central.fleet.pi_reboot import (
    NODE_REBOOT_SECONDS,
    RebootFailure,
    RebootStateName,
    StatedNode,
    reboot_progress,
)
from contracts.layers import NodeFault, NodeRebootOutcome
from contracts.node_state import NodeState

BOOT, NEXT, LATER = (f"{digit * 8}-2222-3333-4444-555555555555" for digit in "123")
ASKED, ANSWERED = 100.0, 101.0
DONE, FAILED, LATE, IN_PROGRESS = (RebootStateName.DONE, RebootStateName.FAILED, RebootStateName.LATE,
                                   RebootStateName.IN_PROGRESS)


def stated(at: float, boot: str, version: str = "v2", wrong=()) -> StatedNode:
    return StatedNode(at, NodeState(serial="s", version=version, boot=boot, wrong=wrong))


def progress(*statements: StatedNode, outcome: NodeRebootOutcome | None | str = "accepted", boot: str | None = BOOT,
             version: str | None = None, now: float = ASKED + 5):
    """`outcome`: what the Node answered, None for no answer, "" while the worker has not asked."""
    body = {"request_id": "r", "reason": "x", "by": "console", "boot": boot, "version": version}
    answered = None if outcome == "" else {**body, "delivered": outcome is not None, "outcome": outcome}
    view = reboot_progress(Ask("r", body, ASKED, answered, None if answered is None else ANSWERED, False), statements,
                           now=now)
    return view.state, view.failure, tuple(step.at for step in view.steps)


def test_only_another_boot_ends_it():
    """Mutation probe: end it on any statement -> a fault stated before it goes down reads done."""
    old = (stated(102, BOOT), stated(103, BOOT, wrong=(NodeFault.TOO_HOT,)))
    assert progress(outcome="") == (IN_PROGRESS, None, (ASKED, None, None))
    assert progress(*old) == (IN_PROGRESS, None, (ASKED, ANSWERED, None))
    assert progress(*old, stated(140, NEXT), stated(900, LATER)) == (DONE, None, (ASKED, ANSWERED, 140))


@pytest.mark.parametrize("answer", ["already_done", "already_rebooting"])
def test_any_answer_that_means_a_new_start_waits_for_it(answer):
    assert progress(stated(102, BOOT), outcome=answer) == (IN_PROGRESS, None, (ASKED, ANSWERED, None))
    assert progress(stated(130, NEXT), outcome=answer)[0] is DONE


def test_an_ask_the_node_did_not_take_ends_there():
    for outcome, failure in ((None, RebootFailure.NOT_DELIVERED), ("reboot_not_possible", RebootFailure.REBOOT_NOT_POSSIBLE)):
        assert progress(stated(140, NEXT), outcome=outcome) == (FAILED, failure, (ASKED, None, None))
    # Recorded before the ask named a boot, or an Install's of a Node Central does not hear.
    for outcome in ("accepted", ""):
        assert progress(stated(140, NEXT), boot=None, outcome=outcome)[:2] == (FAILED, RebootFailure.NOT_DELIVERED)


def test_an_installs_reboot_must_bring_its_version():
    """Mutation probe: ignore the version -> a Node back on its old one reads done."""
    assert progress(stated(140, NEXT, "v3"), version="v3") == (DONE, None, (ASKED, ANSWERED, 140))
    assert progress(stated(140, NEXT, "v2"), stated(300, LATER, "v3"), version="v3") == (
        FAILED, RebootFailure.OTHER_VERSION, (ASKED, ANSWERED, 140))
    assert progress(stated(140, NEXT, "v2"))[0] is DONE      # a person's reboot names none


def test_late_is_a_word_not_an_end():
    over = ASKED + NODE_REBOOT_SECONDS + 1
    assert progress(now=over - 1)[0] is IN_PROGRESS
    assert progress(now=over) == (LATE, None, (ASKED, ANSWERED, None))
    assert progress(stated(over, NEXT), now=over + 1)[0] is DONE


def test_a_node_that_started_again_before_the_worker_asked_reads_done():
    assert progress(stated(130, NEXT), outcome="") == (DONE, None, (ASKED, 130, 130))
