"""Black picture and the black fallback on the Pi (roadmap 2a, #83; Power and the week, slice S2):
"a node test that an off target runs the display's chosen method".

The controller runs over the real DDC/CI and CEC adapters on the fake `ddcutil` and `cec-ctl`
harness (tests/node/display/test_display_power_methods.py) and a fake shell curtain; the backend's
`black` op is then played over a real SEQPACKET pair, the far end speaking the shell's protocol
(Linux). The shell's own curtain is proven in the display harness (tests/native_display_smoke.py).
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
from uuid import uuid4

import pytest
from node.display.test_display_power_methods import (
    OUTPUT,
    WALL_START,
    Clock,
    Compositor,
    Curtain,
    Display,
    Running,
    cec,
    console_off,
    ddc,
    document,
    timetable,
)

from appliance.display_host.power_methods import SignalOffAdapter
from contracts.node_output import Darkness, InForceKind, Power, PowerMethod, PowerResult

LINUX = sys.platform.startswith("linux")
OFF_THEN_ON = ((WALL_START + 60, Power.ON),)


@pytest.fixture
def display(tmp_path):
    return Display(tmp_path)


@pytest.fixture
def running():
    started: list[Running] = []

    def start(adapters, *, black: Curtain | None = None) -> Running:
        subject = Running(adapters, Clock(), black)
        started.append(subject)
        return subject

    yield start
    for subject in started:
        subject.controller.stop()


def test_black_picture_off_shows_black_and_runs_no_power_method_and_its_on_takes_it_down(display, running):
    """Mutation probe (P-black-as-off): run the power method for black picture -> the "no power
    write" assertion fails."""
    subject = running([cec(display), ddc(display)])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(
        Power.OFF, *OFF_THEN_ON, darkness=Darkness.BLACK_PICTURE)))
    (off,) = subject.attempts(1)
    assert (off.in_force.kind, off.in_force.power, off.result) == (
        InForceKind.TIMETABLE, Power.OFF, PowerResult.CONFIRMED)
    assert subject.black.up == {OUTPUT: True}
    assert display.writes() == [] and display.power == "on"      # the display stays on

    subject.clock.wall = WALL_START + 61                          # the set time: on
    _, on = subject.attempts(2)
    assert (on.in_force.power, on.result) == (Power.ON, PowerResult.CONFIRMED)
    assert subject.black.up == {OUTPUT: False} and display.writes() == []


def test_black_picture_the_shell_does_not_confirm_did_not_answer(display, running):
    subject = running([ddc(display)], black=Curtain(answers=False))
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF, darkness=Darkness.BLACK_PICTURE)))
    (attempt,) = subject.attempts(1)
    assert attempt.result is PowerResult.DID_NOT_ANSWER and display.writes() == []


def test_display_off_with_no_answering_method_shows_black_and_reports_not_supported(display, running):
    display.script(ddc=False)
    subject = running([cec(display), ddc(display), SignalOffAdapter(Compositor(outputs=()))])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF, *OFF_THEN_ON)))
    (off,) = subject.attempts(1)
    assert (off.result, off.method) == (PowerResult.NOT_SUPPORTED, None)
    assert subject.controller.report(OUTPUT).result is PowerResult.NOT_SUPPORTED    # the Power tab's answer
    assert subject.black.up == {OUTPUT: True} and display.writes() == []

    subject.clock.wall = WALL_START + 61
    _, on = subject.attempts(2)
    assert on.in_force.power is Power.ON and subject.black.up == {OUTPUT: False}


def test_display_off_with_no_method_and_no_curtain_did_not_answer(display, running):
    """Nothing turned the display off and the shell kept the photos up: never "not supported",
    which Why reads as Resting (the amended U1: a failure during intended darkness shows at once).

    Mutation probe: ignore the curtain's answer -> NOT_SUPPORTED."""
    display.script(ddc=False)
    subject = running([ddc(display)], black=Curtain(answers=False))
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF)))
    (off,) = subject.attempts(1)
    assert (off.result, off.method) == (PowerResult.DID_NOT_ANSWER, None)


def test_a_display_that_does_not_answer_its_named_method_goes_black_and_comes_back(display, running):
    """The Display is set to HDMI-CEC and its TV answers nothing there (signal off would answer, but was
    not chosen): it stays lit, so the photos give way to black until the next on.

    Mutation probes: black for NOT_SUPPORTED alone -> the photos stay up; `dark` true for any off in
    force -> the shell-refuses case below fails."""
    display.script(cec=False, ddc=False)
    compositor = Compositor()
    subject = running([cec(display), ddc(display), SignalOffAdapter(compositor)])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, method=PowerMethod.HDMI_CEC, power=timetable(
        Power.OFF, *OFF_THEN_ON)))
    (off,) = subject.attempts(1)
    assert (off.result, off.method) == (PowerResult.DID_NOT_ANSWER, None)         # still said: it is lit
    assert subject.black.up == {OUTPUT: True} and subject.controller.dark(OUTPUT)
    assert compositor.output_powered(OUTPUT) is Power.ON                          # the choice is kept

    subject.clock.wall = WALL_START + 61
    subject.attempts(2)
    assert subject.black.up == {OUTPUT: False} and not subject.controller.dark(OUTPUT)


def test_photos_nothing_took_down_are_never_called_dark(display, running):
    display.script(cec=False)
    subject = running([cec(display), SignalOffAdapter(Compositor())], black=Curtain(answers=False))
    subject.connect()
    subject.controller.document(OUTPUT, document(1, method=PowerMethod.HDMI_CEC, power=timetable(Power.OFF)))
    (off,) = subject.attempts(1)
    assert off.result is PowerResult.DID_NOT_ANSWER and not subject.controller.dark(OUTPUT)


def test_dark_follows_the_shells_own_word_and_outlasts_the_timetable(display, running):
    """The shell confirms the black late; then the timetable runs out and leaves the display as it is.

    Mutation probe: `dark` copied at the look's end -> the late black is never told."""
    display.script(cec=False)
    curtain = Curtain(answers=False)
    subject = running([cec(display), SignalOffAdapter(Compositor())], black=curtain)
    subject.connect()
    subject.controller.document(OUTPUT, document(1, method=PowerMethod.HDMI_CEC, power=timetable(
        Power.OFF, until=WALL_START + 60)))
    subject.attempts(1)
    curtain.up[OUTPUT] = True
    assert subject.controller.dark(OUTPUT)
    reports = len(subject.sink.reports)
    subject.clock.wall = WALL_START + 61
    subject.looked(reports + 1)
    assert subject.controller.report(OUTPUT).in_force.kind is InForceKind.TIMETABLE_RAN_OUT
    assert subject.controller.dark(OUTPUT)


def test_a_black_the_morning_cannot_take_down_is_covered_and_not_dark(display, running):
    display.script(cec=False)
    curtain = Curtain()
    subject = running([cec(display), SignalOffAdapter(Compositor())], black=curtain)
    subject.connect()
    subject.controller.document(OUTPUT, document(1, method=PowerMethod.HDMI_CEC, power=timetable(
        Power.OFF, *OFF_THEN_ON)))
    subject.attempts(1)
    curtain.answers = False
    subject.clock.wall = WALL_START + 61
    subject.attempts(2)
    assert subject.controller.covered(OUTPUT) and not subject.controller.dark(OUTPUT)


@pytest.mark.parametrize("cec_wakes", [True, False])
def test_an_on_brings_back_a_signal_an_earlier_off_stopped(display, running, cec_wakes):
    """Best detected stopped the signal at night; by morning HDMI-CEC answers, or was chosen and does not.

    Mutation probe: an on through its own method alone -> the signal stays off, "confirmed"."""
    display.script(cec=False, ddc=False)
    compositor = Compositor()
    subject = running([cec(display), SignalOffAdapter(compositor)])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF, *OFF_THEN_ON)))
    (off,) = subject.attempts(1)
    assert off.result is PowerResult.SIGNAL_STOPPED and compositor.output_powered(OUTPUT) is Power.OFF
    if cec_wakes:
        display.script(cec=True)
    else:
        subject.controller.document(OUTPUT, document(2, method=PowerMethod.HDMI_CEC, power=timetable(
            Power.OFF, *OFF_THEN_ON)))
    subject.clock.wall = WALL_START + 61
    _, on = subject.attempts(2)
    assert on.result is (PowerResult.CONFIRMED if cec_wakes else PowerResult.DID_NOT_ANSWER)
    assert compositor.output_powered(OUTPUT) is Power.ON and not subject.controller.dark(OUTPUT)


class Deaf(SignalOffAdapter):
    """A method that reads on and does nothing when it is asked to turn off."""

    def set(self, output_id, power, *, timeout):
        return PowerResult.DID_NOT_ANSWER


def test_a_method_that_reads_but_does_not_turn_off_goes_black_and_a_repeat_shows_no_photo(display, running):
    """Mutation probe: lower the curtain before a second off -> `asked` holds a False."""
    subject = running([Deaf(Compositor())])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF)))
    (off,) = subject.attempts(1)
    assert (off.method, off.result) == (PowerMethod.SIGNAL_OFF, PowerResult.DID_NOT_ANSWER)
    assert subject.black.up == {OUTPUT: True} and subject.controller.dark(OUTPUT)
    subject.controller.document(OUTPUT, document(2, power=timetable(Power.OFF, test=console_off())))
    subject.attempts(2)
    assert (OUTPUT, False) not in subject.black.asked


def test_a_display_that_answers_a_later_off_needs_no_black(display, running):
    """The curtain an unanswered off left up comes down once the display itself is off."""
    display.script(ddc=False)
    subject = running([ddc(display), SignalOffAdapter(Compositor())])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, method=PowerMethod.DDC_CI, power=timetable(Power.OFF)))
    subject.attempts(1)
    assert subject.black.up == {OUTPUT: True}
    display.script(ddc=True)
    subject.controller.document(OUTPUT, document(2, method=PowerMethod.DDC_CI, power=timetable(
        Power.OFF, test=console_off())))
    _, off = subject.attempts(2)
    assert off.result is PowerResult.CONFIRMED and display.power == "standby"
    assert subject.black.up == {OUTPUT: False} and subject.controller.dark(OUTPUT)


def test_an_on_whose_curtain_stays_up_did_not_answer(display, running):
    """The display is on through DDC/CI, but the shell does not confirm taking the black curtain
    down: the photos are not on screen, so the on did not happen.

    Mutation probe: drop the `lowered is False` check -> CONFIRMED."""
    curtain = Curtain(answers=False)
    curtain.up[OUTPUT] = True                       # a night with no method left it up
    subject = running([ddc(display)], black=curtain)
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.ON)))
    (on,) = subject.attempts(1)
    assert (on.method, on.result) == (PowerMethod.DDC_CI, PowerResult.DID_NOT_ANSWER)
    assert (OUTPUT, False) in curtain.asked and display.power == "on"


def test_black_pictures_on_after_a_test_off_brings_the_display_itself_back_on(display, running):
    """The 1b test turns the display off through its method; when it ends, black picture's "on"
    must bring the display on too, not only lower the curtain, and the result describes the
    display.

    Mutation probe: black picture's on lowers the curtain only -> the display stays in standby."""
    subject = running([ddc(display)])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(
        Power.ON, test=console_off(300), darkness=Darkness.BLACK_PICTURE)))
    subject.attempts(1)
    assert display.power == "standby"
    subject.clock.now += 301                                     # the test ends on the Pi's count
    _, on = subject.attempts(2)
    assert (on.in_force.kind, on.in_force.power, on.method, on.result) == (
        InForceKind.TIMETABLE, Power.ON, PowerMethod.DDC_CI, PowerResult.CONFIRMED)
    assert display.power == "on" and subject.black.up.get(OUTPUT) is not True


def test_switching_to_black_picture_during_night_off_is_acted_on_and_the_morning_turns_it_on(
        display, running):
    """A darkness change is a change the Pi acts on (`acts_on_new_document`), and the morning's on
    brings back a display the night had turned off.

    Mutation probe: `acts_on_new_document` comparing kind and power only -> no second attempt."""
    subject = running([ddc(display)])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF, *OFF_THEN_ON)))
    subject.attempts(1)
    assert display.power == "standby"
    subject.controller.document(OUTPUT, document(2, power=timetable(
        Power.OFF, *OFF_THEN_ON, darkness=Darkness.BLACK_PICTURE)))
    _, black = subject.attempts(2)
    assert (black.for_change, black.result) == (2, PowerResult.CONFIRMED)
    assert subject.black.up == {OUTPUT: True}
    subject.clock.wall = WALL_START + 61                          # the set time: on
    _, _, on = subject.attempts(3)
    assert (on.in_force.power, on.result) == (Power.ON, PowerResult.CONFIRMED)
    assert display.power == "on" and subject.black.up == {OUTPUT: False}


def test_an_on_through_a_method_takes_the_black_curtain_down_first(display, running):
    """A display-off night on a display no method answered shows black; when a method answers at
    the morning's on, the display powers on AND the curtain comes down.

    Mutation probe: no curtain-down in the method branch -> the picture stays black."""
    display.script(ddc=False)
    subject = running([ddc(display)])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF, *OFF_THEN_ON)))
    (off,) = subject.attempts(1)
    assert off.result is PowerResult.NOT_SUPPORTED and subject.black.up == {OUTPUT: True}
    display.script(ddc=True)
    subject.clock.wall = WALL_START + 61
    _, on = subject.attempts(2)
    assert (on.method, on.result) == (PowerMethod.DDC_CI, PowerResult.CONFIRMED)
    assert subject.black.up == {OUTPUT: False}


def test_display_off_with_ddc_runs_ddc_and_shows_no_black(display, running):
    subject = running([cec(display), ddc(display)])
    subject.connect()
    subject.controller.document(OUTPUT, document(1, power=timetable(Power.OFF)))
    (attempt,) = subject.attempts(1)
    assert (attempt.method, attempt.result) == (PowerMethod.DDC_CI, PowerResult.CONFIRMED)
    assert display.power == "standby" and display.writes() == [["--bus", "13", "--noconfig", "setvcp", "D6", "4"]]
    assert (OUTPUT, True) not in subject.black.asked


@pytest.mark.skipif(not LINUX, reason="the shell's control socket is SOCK_SEQPACKET with SO_PEERCRED (Linux)")
def test_the_backend_puts_the_shells_black_curtain_up_and_down():
    """The runner's BlackPicture over WestonBackend on a real SEQPACKET pair, the far end playing
    the shell: `black` sends the op and is confirmed by the shell's `black` event; an Output the
    shell no longer has is no curtain."""
    from appliance.display_host.runner import ShellBlackPicture
    from appliance.display_host.weston import WestonBackend

    ours, shell = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    boot, incarnation = uuid4(), uuid4()
    output = {"kernel_boot_id": str(boot), "display_host_incarnation": str(incarnation),
              "output_id": OUTPUT, "connection_generation": 1, "mode_generation": 1}

    def send(value):
        shell.send(json.dumps(value).encode())

    send({"event": "hello", "protocol": 1, "boot_id": str(boot), "incarnation_id": str(incarnation)})
    send({"event": "output", "output": output, "connected": True, "width": 640, "height": 480,
          "power": "on", "black": False})
    asked = []

    def play_shell(times: int) -> None:
        for _ in range(times):
            request = json.loads(shell.recv(16384))
            asked.append(request)
            send({"event": "black", "output_id": request["output_id"], "on": request["on"]})
            send({"event": "response", "request_id": request["request_id"], "accepted": True})

    with ours, shell:
        backend = WestonBackend(ours, display_uid=os.getuid(), compositor_pid=os.getpid(),
                                verify_process=lambda grant: True,
                                process_alive=lambda grant: True)
        backend.initialize()
        black = ShellBlackPicture(backend)
        assert black.shown(OUTPUT) is None and not black.show(OUTPUT, True, timeout=1)   # not seen yet
        backend.dispatch()
        assert black.shown(OUTPUT) is False
        playing = threading.Thread(target=play_shell, args=(2,))
        playing.start()
        assert black.show(OUTPUT, True, timeout=2) and black.shown(OUTPUT) is True
        assert black.show(OUTPUT, False, timeout=2) and black.shown(OUTPUT) is False
        playing.join(5)
        assert [(request["op"], request["on"], request["output"]) for request in asked] == [
            ("black", True, output), ("black", False, output)]
        send({"event": "output", "output": {**output, "connection_generation": 2, "mode_generation": 2},
              "connected": False, "width": 0, "height": 0, "power": "on", "black": False})
        backend.dispatch()
        assert black.shown(OUTPUT) is None
