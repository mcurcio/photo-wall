"""A display an external controller switches (decision 0065): what the Pi asks, what it says came of it, and that
the photos are gone whatever the controller does. The Pi's own tools are real executables here as in
test_display_power_methods.py, whose display must stay untouched throughout."""
from __future__ import annotations

import pytest
from node.display.test_display_power_methods import (
    IDENTITY,
    OUTPUT,
    WALL_START,
    Compositor,
    Curtain,
    Display,
    Running,
    cec,
    console_off,
    ddc,
    document,
    timetable,
    until,
)

from appliance.display_host.external_switch import ANSWER_SECONDS
from appliance.display_host.power_methods import SignalOffAdapter
from contracts.node_output import Darkness, InForceKind, Power, PowerMethod, PowerResult
from contracts.node_switch import AnsweredAsk, PowerSwitches, SwitchSaid, SwitchWaiting

ELEVEN_PM = WALL_START + 7 * 3600
SEVEN_AM = ELEVEN_PM + 8 * 3600
NIGHT = timetable(Power.ON, (ELEVEN_PM, Power.OFF), (SEVEN_AM, Power.ON))


class House:
    """The Pi with a display only an external switch turns off, and the controller's side of the talk."""

    def __init__(self, tmp_path, *, black: Curtain | None = None, compositor: Compositor | None = None) -> None:
        self.display = Display(tmp_path)
        self.compositor = compositor or Compositor()
        self.running = Running([cec(self.display), ddc(self.display), SignalOffAdapter(self.compositor)], black=black)
        self.controller, self.sink, self.clock = self.running.controller, self.running.sink, self.running.clock
        self.black = self.running.black

    def send(self, change: int, power=NIGHT, test=None, method=PowerMethod.EXTERNAL) -> None:
        part = power if test is None else timetable(Power.ON, (ELEVEN_PM, Power.OFF), (SEVEN_AM, Power.ON), test=test)
        self.controller.document(OUTPUT, document(change, power=part, method=method))

    def asks(self) -> list:
        """Every ask so far, in order."""
        seen = {port.ask.id: port.ask for each in self.sink.switches for port in each.ports}
        return list(seen.values())

    def asked(self, count: int):
        until(lambda: len(self.asks()) >= count, 15)
        assert len(self.asks()) == count
        return self.asks()[-1]

    def says(self, ask=None, followed: bool | None = None, reads: Power | None = None,
             waiting: SwitchWaiting | None = None) -> None:
        answered = None if followed is None else AnsweredAsk(ask=ask.id, followed=followed)
        self.controller.switched(SwitchSaid(output_id=OUTPUT, reads=reads, answered=answered, waiting=waiting))

    def report(self):
        return self.controller.report(OUTPUT)

    def on(self) -> None:
        """Running as by day: its first ask, on, followed."""
        self.running.connect()
        self.send(1)
        self.says(self.asked(1), True, Power.ON)


@pytest.fixture
def house(tmp_path):
    houses: list[House] = []

    def make(**options) -> House:
        houses.append(House(tmp_path, **options))
        return houses[-1]

    yield make
    for each in houses:
        each.controller.stop()
        assert each.display.writes() == []      # the Pi never switches the display itself


def test_it_says_it_has_the_method_before_anything_is_asked(house):
    """Central offers the method to a Pi that states the key at all."""
    assert house().sink.switches == [PowerSwitches(ports=())]


def test_night_off_blackens_the_picture_asks_and_reports_only_what_the_switch_did(house):
    """Mutation probe (P-result-at-ask): report CONFIRMED when the ask is made -> Resting is said of a lit TV."""
    subject = house()
    subject.on()
    assert subject.report().result is PowerResult.CONFIRMED and subject.report().method is PowerMethod.EXTERNAL
    subject.clock.wall = float(ELEVEN_PM)
    ask = subject.asked(2)
    assert ask.wanted is Power.OFF
    assert subject.black.up[OUTPUT] and subject.controller.dark(OUTPUT)          # dark before the switch moves
    assert subject.report().in_force.power is Power.ON                           # nothing is claimed of the off yet
    subject.says(ask, True, Power.OFF)
    report = subject.report()
    assert (report.in_force.power, report.result, report.for_change) == (Power.OFF, PowerResult.CONFIRMED, 1)
    assert subject.black.up[OUTPUT]                                              # black stays under a dark TV
    subject.clock.wall = float(SEVEN_AM)
    ask = subject.asked(3)
    assert ask.wanted is Power.ON and not subject.black.up[OUTPUT]
    subject.says(ask, True, Power.ON)
    assert [(one.in_force.power, one.result) for one in subject.sink.attempts] == [
        (Power.ON, PowerResult.CONFIRMED), (Power.OFF, PowerResult.CONFIRMED), (Power.ON, PowerResult.CONFIRMED)]


def test_a_switch_that_did_not_follow_leaves_black_and_did_not_answer_and_is_not_asked_again(house):
    subject = house()
    subject.on()
    subject.clock.wall = float(ELEVEN_PM)
    subject.says(subject.asked(2), False, Power.ON)
    assert subject.report().result is PowerResult.DID_NOT_ANSWER
    assert subject.controller.dark(OUTPUT)                                       # by the curtain
    subject.clock.ticks(3)
    assert len(subject.asks()) == 2


def test_nobody_answering_is_said_after_a_minute_and_a_late_answer_still_counts(house):
    """Mutation probe (P-drop-late): ignore an answer after the minute -> the Power tab says it stayed on all night."""
    subject = house()
    subject.on()
    subject.clock.wall = float(ELEVEN_PM)
    ask = subject.asked(2)
    subject.says(waiting=SwitchWaiting.SWITCH_OFFLINE)
    subject.clock.ticks(2)
    assert subject.report().in_force.power is Power.ON
    subject.clock.now += ANSWER_SECONDS
    until(lambda: subject.report().result is PowerResult.DID_NOT_ANSWER, 15)
    assert subject.sink.switches[-1].ports[0].said.waiting is SwitchWaiting.SWITCH_OFFLINE
    subject.says(ask, True, Power.OFF)
    assert subject.report().result is PowerResult.CONFIRMED and len(subject.asks()) == 2


def test_an_answer_to_an_older_ask_settles_nothing(house):
    subject = house()
    subject.on()
    subject.send(2, test=console_off())
    first = subject.asked(2)
    subject.send(3)                                   # Turn on: the test is gone before it was answered
    second = subject.asked(3)
    subject.says(first, True, Power.OFF)
    assert subject.report().for_change == 1
    subject.says(second, True, Power.ON)
    assert (subject.report().for_change, subject.report().result) == (3, PowerResult.CONFIRMED)


def test_the_consoles_test_asks_off_and_then_on_when_its_time_is_up(house):
    subject = house()
    subject.on()
    subject.send(2, test=console_off(300))
    ask = subject.asked(2)
    subject.says(ask, True, Power.OFF)
    assert subject.report().in_force.kind is InForceKind.TEST and subject.report().result is PowerResult.CONFIRMED
    subject.clock.now += 301
    assert subject.asked(3).wanted is Power.ON


def test_a_display_that_comes_back_is_not_asked_again_but_black_is_put_back(house):
    """Switching it makes it leave and come back: asking each time would switch it for ever, and would fight
    the person who turned it on by hand.
    Mutation probe (P-ask-appeared): ask at every appearance -> a third ask."""
    subject = house()
    subject.on()
    subject.clock.wall = float(ELEVEN_PM)
    ask = subject.asked(2)
    subject.running.connect(False)                    # before its answer is heard
    subject.says(ask, True, Power.OFF)
    assert subject.controller.display_facts(OUTPUT).drops_signal_when_off
    subject.black.up[OUTPUT] = False                  # the shell's output went with the display
    subject.running.connect()
    until(lambda: subject.black.up[OUTPUT], 15)
    subject.clock.ticks(2)
    assert len(subject.asks()) == 2 and subject.controller.dark(OUTPUT)
    assert subject.report().result is PowerResult.CONFIRMED


def test_a_document_that_wants_the_same_while_an_ask_is_open_is_answered_when_it_settles(house):
    subject = house()
    subject.on()
    subject.clock.wall = float(ELEVEN_PM)
    ask = subject.asked(2)
    subject.send(2, power=timetable(Power.OFF, (SEVEN_AM, Power.ON)))
    subject.clock.ticks(2)
    assert subject.report().for_change == 1
    subject.says(ask, True, Power.OFF)
    assert (subject.report().for_change, subject.report().result) == (2, PowerResult.CONFIRMED)
    assert len(subject.asks()) == 2


def test_black_picture_leaves_the_switch_alone_at_night(house):
    subject = house()
    subject.running.connect()
    subject.send(1, power=timetable(Power.OFF, (SEVEN_AM, Power.ON), darkness=Darkness.BLACK_PICTURE))
    subject.running.attempts(1)
    assert subject.asks() == [] and subject.black.up[OUTPUT] and subject.report().result is PowerResult.CONFIRMED
    subject.clock.wall = float(SEVEN_AM)
    assert subject.asked(1).wanted is Power.ON


def test_an_on_restarts_a_signal_the_method_before_stopped(house):
    compositor = Compositor()
    compositor.powered[OUTPUT] = Power.OFF
    subject = house(compositor=compositor)
    subject.on()
    assert compositor.powered[OUTPUT] is Power.ON and subject.report().result is PowerResult.CONFIRMED


def test_an_on_under_a_curtain_the_shell_keeps_up_is_not_called_done(house):
    """The TV is on, and no photo is seen on it."""
    black = Curtain(answers=False)
    black.up[OUTPUT] = True
    subject = house(black=black)
    subject.on()
    assert subject.report().result is PowerResult.DID_NOT_ANSWER


def test_what_the_display_once_answered_no_longer_stands(house):
    subject = house()
    subject.on()
    subject.controller._ports[OUTPUT].display.answer = object()       # heard under the method before
    subject.clock.wall = float(ELEVEN_PM)
    subject.says(subject.asked(2), True, Power.OFF)
    facts = subject.controller.display_facts(OUTPUT)
    assert (facts.answer, facts.asked_in_vain, facts.last_power_change) == (None, False, PowerResult.CONFIRMED)
    assert facts.identity == IDENTITY


def test_another_method_chosen_while_an_ask_is_open_does_the_off_itself(tmp_path):
    """Mutation probe (P-orphan-ask): only forget the ask -> the display stays on and nothing says so."""
    subject = House(tmp_path)
    try:
        subject.on()
        subject.clock.wall = float(ELEVEN_PM)
        subject.asked(2)
        subject.send(2, method=PowerMethod.DDC_CI)
        until(lambda: subject.report().method is PowerMethod.DDC_CI, 15)
        assert subject.display.power == "standby" and subject.report().result is PowerResult.CONFIRMED
        assert subject.sink.switches[-1] == PowerSwitches(ports=())
    finally:
        subject.controller.stop()


def test_a_word_on_a_port_nothing_was_asked_of_is_nothing(house):
    subject = house()
    subject.says(reads=Power.ON)
    assert subject.sink.switches == [PowerSwitches(ports=())] and subject.sink.attempts == []


class Shell(Curtain):
    """The curtain as Weston's shell keeps it: it can do nothing on an output that is not there (weston.py)."""

    def __init__(self) -> None:
        super().__init__()
        self.there = True

    def show(self, output_id, black, *, timeout):
        if self.there:
            return super().show(output_id, black, timeout=timeout)
        self.asked.append((output_id, black))
        return False

    def shown(self, output_id):
        return super().shown(output_id) if self.there else None


@pytest.mark.parametrize("answered_first", [True, False])
def test_an_on_asked_while_the_display_is_away_is_done_once_the_switch_followed(house, answered_first):
    """A TV that leaves its port when it is switched off: its on finds no output to take the curtain from.
    Mutation probe: freeze `no_picture` at the ask -> every morning reads "did not answer"."""
    black = Shell()
    subject = house(black=black)
    subject.on()
    subject.clock.wall = float(ELEVEN_PM)
    subject.says(subject.asked(2), True, Power.OFF)
    subject.running.connect(False)
    black.there = False
    subject.clock.wall = float(SEVEN_AM)
    ask = subject.asked(3)
    if answered_first:
        subject.says(ask, True, Power.ON)
    black.there, black.up[OUTPUT] = True, True
    subject.running.connect()
    until(lambda: not black.up[OUTPUT], 15)
    if not answered_first:
        subject.says(ask, True, Power.ON)
    until(lambda: subject.report().in_force.power is Power.ON and subject.report().result is PowerResult.CONFIRMED, 15)
    assert len(subject.asks()) == 3


def test_an_on_that_comes_back_to_a_curtain_the_shell_keeps_up_is_taken_back(house):
    black = Shell()
    subject = house(black=black)
    subject.on()
    assert subject.report().result is PowerResult.CONFIRMED
    subject.running.connect(False)
    black.up[OUTPUT], black.answers = True, False
    subject.running.connect()
    until(lambda: subject.report().result is PowerResult.DID_NOT_ANSWER, 15)
    assert len(subject.asks()) == 1


def test_an_off_that_asks_nothing_takes_back_an_ask_still_open(house):
    """A test's off nobody carried out yet must not switch the TV off in a night that only blackens the picture."""
    night = timetable(Power.ON, (ELEVEN_PM, Power.OFF), (SEVEN_AM, Power.ON), darkness=Darkness.BLACK_PICTURE)
    subject = house()
    subject.running.connect()
    subject.send(1, power=night)
    subject.asked(1)                                  # on, and nobody answers
    subject.clock.wall = float(ELEVEN_PM)
    until(lambda: subject.report().in_force is not None and subject.report().in_force.power is Power.OFF, 15)
    assert subject.sink.switches[-1] == PowerSwitches(ports=())
    subject.clock.now += ANSWER_SECONDS
    subject.clock.ticks(3)
    assert (subject.report().in_force.power, subject.report().result) == (Power.OFF, PowerResult.CONFIRMED)


def test_a_test_that_arrives_as_the_display_comes_back_is_asked(house):
    """Mutation probe: skip the ask by the power alone -> the Power tab waits for the Frame for ever."""
    subject = house()
    subject.on()
    subject.clock.wall = float(ELEVEN_PM)
    subject.says(subject.asked(2), True, Power.OFF)
    with subject.controller._wake:                    # both before the worker looks
        subject.running.connect(False)
        subject.running.connect()
        subject.send(2, test=console_off())
    subject.says(subject.asked(3), True, Power.OFF)
    until(lambda: subject.report().for_change == 2, 15)


def test_a_method_chosen_while_the_picture_is_being_blackened_is_the_one_used(tmp_path):
    """Mutation probe: ask without reading the method again -> an ask nobody wants, and the display stays on."""
    class Choosing(Curtain):
        chosen = None

        def show(self, output_id, black, *, timeout):
            if black and self.chosen is not None:
                chosen, self.chosen = self.chosen, None
                chosen()
            return super().show(output_id, black, timeout=timeout)

    black = Choosing()
    subject = House(tmp_path, black=black)
    try:
        subject.on()
        black.chosen = lambda: subject.send(2, method=PowerMethod.DDC_CI)
        subject.clock.wall = float(ELEVEN_PM)
        until(lambda: subject.report().method is PowerMethod.DDC_CI, 15)
        assert subject.display.power == "standby" and len(subject.asks()) == 1
    finally:
        subject.controller.stop()
