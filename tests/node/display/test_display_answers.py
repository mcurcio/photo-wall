"""What the display itself answered, as the power controller keeps it (decision 0038, step 5;
output_power.py `display_facts`): from the asks it already makes, never one more."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from node.display.test_display_power_methods import (
    BEST_DETECTED,
    IDENTITY,
    OUTPUT,
    Compositor,
    Curtain,
    Sink,
    console_off,
    document,
    timetable,
)

from appliance.display_host.external_switch import ExternalSwitches
from appliance.display_host.output_power import OutputPowerController, Trigger
from contracts.layers import DisplayWord
from contracts.node_output import Darkness, DisplayIdentity, Power, PowerMethod, PowerResult

OTHER_DISPLAY = DisplayIdentity("SAM", 1, "TV", None)


class Screen:
    """A display that answers one channel: `power` None is silence."""
    method = PowerMethod.DDC_CI

    def __init__(self) -> None:
        self.power: Power | None = Power.ON
        self.takes, self.other, self.asks = True, False, []

    def read(self, output_id, *, timeout):
        self.asks.append("read")
        return self.power

    def set(self, output_id, power, *, timeout):
        self.asks.append("set")
        if not self.takes or self.power is None:
            return PowerResult.DID_NOT_ANSWER
        self.power = power
        return PowerResult.CONFIRMED

    def showing_other_input(self, output_id, *, timeout):
        self.asks.append("other_input")
        return self.other


class SignalOff:
    """Signal off alone: the compositor answers, the display never does."""
    method = PowerMethod.SIGNAL_OFF

    def __init__(self) -> None:
        self.compositor = Compositor()

    def read(self, output_id, *, timeout):
        return self.compositor.output_powered(output_id)

    def set(self, output_id, power, *, timeout):
        self.compositor.output_power(output_id, power, timeout=timeout)
        return PowerResult.SIGNAL_STOPPED


class Port:
    """The controller, looked at by hand (no worker): a look is what its thread would do."""

    def __init__(self, *adapters, drops=frozenset()) -> None:
        self.now = 50.0
        self.controller = OutputPowerController(
            {one.method: one for one in adapters}, Sink(),
            SimpleNamespace(monotonic=lambda: self.now, time=lambda: 1_791_820_800.0), Curtain(),
            ExternalSwitches(lambda _switches: None),
            drops_signal=drops)
        self.plug()

    def plug(self, connected=True, identity=IDENTITY) -> None:
        self.controller.output(OUTPUT, connected=connected, identity=identity if connected else None, modes=())

    def look(self, wanted=None) -> None:
        if wanted is not None:
            self.controller.document(OUTPUT, wanted)
        self.controller._act(OUTPUT, Trigger.CHANGE)

    @property
    def facts(self):
        return self.controller.display_facts(OUTPUT)

    @property
    def word(self):
        return None if self.facts.answer is None else self.facts.answer.word


def test_the_first_look_says_what_the_display_reads_and_when():
    port = Port(Screen())
    assert port.controller.display_facts("HDMI-A-2").connected is None and port.word is None
    port.look()
    assert (port.word, port.facts.answer.at_ms, port.facts.asked_in_vain) == (DisplayWord.ON, 50_000, False)
    assert port.facts.identity == IDENTITY and port.facts.last_power_change is None


def test_a_change_that_is_confirmed_is_the_displays_own_word():
    screen = Screen()
    port = Port(screen)
    port.look(document(1, console_off()))
    assert (port.word, port.facts.last_power_change) == (DisplayWord.OFF, PowerResult.CONFIRMED)
    assert screen.asks == ["read", "read", "set"]           # the check, the read before the write: today's


@pytest.mark.parametrize("silence", ["all", "write"])
def test_a_display_asked_in_vain_keeps_its_last_answer(silence):
    screen = Screen()
    port = Port(screen)
    port.look()
    port.now = 99.0
    screen.power, screen.takes = (None, True) if silence == "all" else (Power.ON, False)
    port.look(document(1, console_off()))
    assert port.word is DisplayWord.ON and port.facts.asked_in_vain
    screen.power, screen.takes = Power.OFF, True
    port.look(document(2, console_off()))
    assert port.word is DisplayWord.OFF and not port.facts.asked_in_vain


def test_a_display_on_another_input_says_so():
    screen = Screen()
    screen.other = True
    port = Port(screen)
    port.look(document(1, console_off(), never_off_on_other_input=True))
    assert (port.word, port.facts.last_power_change) == (DisplayWord.ANOTHER_INPUT, PowerResult.ANOTHER_INPUT)


def test_what_the_pi_does_to_its_picture_is_never_an_answer():
    """Mutation probe: signal off's result heard -> a display that never spoke reads Off."""
    port = Port(SignalOff())
    port.look(document(1, console_off()))
    assert port.word is None and not port.facts.asked_in_vain
    assert port.facts.last_power_change is PowerResult.SIGNAL_STOPPED
    silent = Screen()
    silent.power = None
    port = Port(silent, SignalOff())
    port.look(document(1, console_off()))
    assert port.word is None and port.facts.asked_in_vain


NIGHT = timetable(Power.OFF)
BLACK = timetable(Power.OFF, darkness=Darkness.BLACK_PICTURE)


@pytest.mark.parametrize(("power", "drops"), [(None, False), (timetable(), False), (NIGHT, True), (BLACK, False)],
                         ids=["no document", "on", "off", "black picture"])
def test_only_a_display_that_leaves_while_switched_off_drops_its_signal(power, drops):
    """Mutation probe: any disconnect -> a pulled cable reads as normal at night."""
    port = Port(Screen())
    if power is not None:
        port.look(document(1, power=power, method=BEST_DETECTED))
    port.plug(False)
    assert port.facts.drops_signal_when_off is drops and port.facts.identity == IDENTITY
    port.plug()
    assert port.facts.drops_signal_when_off is drops


def test_a_display_that_did_not_turn_off_and_leaves_is_a_cable_out():
    """Mutation probe: any off in force -> a cable pulled from a lit display is excused every night."""
    screen = Screen()
    screen.takes = False
    port = Port(screen)
    port.look(document(1, power=timetable(Power.OFF)))
    port.plug(False)
    assert port.facts.drops_signal_when_off is False


def test_another_display_on_the_port_starts_anew_and_a_known_one_is_recognised():
    port = Port(Screen(), drops=frozenset({OTHER_DISPLAY}))
    port.look(document(1, console_off()))
    port.plug(False)
    port.plug(identity=OTHER_DISPLAY)
    facts = port.facts
    assert (facts.identity, facts.answer, facts.last_power_change, facts.drops_signal_when_off) == (
        OTHER_DISPLAY, None, None, True)
