"""The words of the Pi's own page (decision 0055). They are the console's: its one home for each layer's
words is central/console/src/domain/*-words.ts, which a Pi's package cannot carry, so this is a copy that
tests/node/page/test_page_words.py holds to it, word for word. What the console says by linking to
another page is worded here for a page that has none. Pure data.
"""
from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from contracts.layers import (
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortConnection,
    PortReason,
    StartStepName,
)

CANT_TELL_WORD: Final = "Can't tell"
HEALTHY: Final = "Healthy"
STARTING: Final = "Starting"

NODE_FAULTS: Final[Mapping[NodeFault, str]] = MappingProxyType({
    NodeFault.TOO_HOT: "Too hot", NodeFault.LOW_POWER: "Low power", NodeFault.STORAGE_LOW: "Storage low",
    NodeFault.CLOCK_NOT_SET: "Clock not set", NodeFault.START_FAILED: "Could not start fully",
    NodeFault.PART_STOPPED: "Part of its software stopped"})
# What each fault means and what to do; START_FAILED says its step (START_STEPS).
NODE_FAULT_SAYS: Final[Mapping[NodeFault, str]] = MappingProxyType({
    NodeFault.TOO_HOT: "Too hot: it slows itself down. Give it more air, or a cooler place.",
    NodeFault.LOW_POWER: "Low power: its power supply does not give enough. Use the one made for it, and check the cable.",
    NodeFault.STORAGE_LOW: "Storage low: it is nearly out of room to work in. A reboot empties it.",
    NodeFault.CLOCK_NOT_SET: "Clock not set: it has no time from the network. Check that the network lets it reach a time server.",
    NodeFault.PART_STOPPED: "Something it needs has stopped, and a reboot starts it again."})
START_STEPS: Final[Mapping[StartStepName, str]] = MappingProxyType({
    StartStepName.HANDOFF: "taking over from the network start", StartStepName.STORAGE: "preparing its storage",
    StartStepName.PREPARE_PLAYER: "preparing the Player"})
NODE_SILENT: Final = "The part of the Node that says how it is has stopped."

PLAYER_STATES: Final[Mapping[PlayerWord, str]] = MappingProxyType({
    PlayerWord.STARTING_UP: "Starting up", PlayerWord.RUNNING: "Running", PlayerWord.NOT_RESPONDING: "Not responding",
    PlayerWord.STOPPED: "Stopped", PlayerWord.CANT_TELL: CANT_TELL_WORD})
PLAYER_NOTES: Final[Mapping[PlayerNote, str]] = MappingProxyType({
    PlayerNote.LOW_ON_OPEN_FILES: "Low on open files", PlayerNote.OUT_OF_OPEN_FILES: "Out of open files",
    PlayerNote.NO_GRAPHICS_PROCESSOR: "No graphics processor", PlayerNote.CANNOT_DRAW: "Could not start drawing"})
PLAYER_NOTE_SAYS: Final[Mapping[PlayerNote, str]] = MappingProxyType({
    PlayerNote.LOW_ON_OPEN_FILES: "Running low on open files: it may stop loading photos soon.",
    PlayerNote.OUT_OF_OPEN_FILES: "Out of open files: it cannot load photos.",
    PlayerNote.NO_GRAPHICS_PROCESSOR: "Drawing without the graphics processor: pictures may stutter.",
    PlayerNote.CANNOT_DRAW: "Could not start drawing: it runs, and shows nothing."})
PLAYER_STARTING_SAYS: Final = "It becomes Running by itself."
PLAYER_NOT_RESPONDING_SAYS: Final = "It stopped answering, and nothing restarts it by itself."
PLAYER_STOPPED_SAYS: Final[Mapping[PlayerStopped, str]] = MappingProxyType({
    PlayerStopped.ENDED: "It ended, and nothing restarts it by itself.",
    PlayerStopped.COULD_NOT_START: "It could not be started.",
    PlayerStopped.NOT_PREPARED: "Its software could not be prepared."})
PLAYER_STOPPED_UNSAID: Final = "Nothing restarts it by itself."
PLAYER_UNKNOWN: Final = "The Node cannot say what its Player is doing now."

PORT_STATES: Final[Mapping[PortConnection, str]] = MappingProxyType({
    PortConnection.CONNECTED: "Connected", PortConnection.DISCONNECTED: "Disconnected",
    PortConnection.CANT_TELL: CANT_TELL_WORD})
PORT_UNKNOWN: Final = "The Node cannot say what is on this port now."
CHECK_CABLE: Final = "Check the cable at both ends, and that the display has power."
DROPS_WHEN_OFF: Final = "This display also does this when it is switched off."
NO_FRAME: Final = "No Frame is placed here."
SEE_PLAYER: Final = "see Player."
# Why there is no picture, after "No picture since 14:25: ".
PORT_REASONS: Final[Mapping[PortReason, str]] = MappingProxyType({
    PortReason.OFF_ON_PURPOSE: "it is off on purpose.",
    PortReason.NO_FRAME_PLACED: "the Node has not been told which Frame is here.",
    PortReason.NO_PLAYER: "the Player has not reached this port."})
PLAYER_REASONS: Final[Mapping[PlayerReason, str]] = MappingProxyType({
    PlayerReason.NO_PLAN: "the Player has no plan from Central.",
    PlayerReason.NO_TIME: "the Player has no time from Central, so it cannot start the show.",
    PlayerReason.PHOTO_NOT_ARRIVED: "the photo has not arrived.",
    PlayerReason.PHOTO_CANNOT_BE_DRAWN: "the Player could not draw the photo.",
    PlayerReason.WAITING_TO_START: "the Player is waiting for Central to start the photo.",
    PlayerReason.NO_PHOTO_FOR_IT: "there is no photo for this Frame.",
    PlayerReason.PLAYER_CANNOT_DRAW: SEE_PLAYER})
NO_REASON: Final = ", and nothing on the Node says why."

DISPLAY_STATES: Final[Mapping[DisplayWord, str]] = MappingProxyType({
    DisplayWord.ON: "On", DisplayWord.OFF: "Off", DisplayWord.ANOTHER_INPUT: "On another input",
    DisplayWord.NOT_RESPONDING: "Not responding", DisplayWord.CANT_TELL: CANT_TELL_WORD})
DISPLAY_NOT_ASKED: Final = "This display has not been asked yet: it is, when its power next changes."
DISPLAY_CANNOT_SAY: Final = "This display has no way to say whether it is on."
DISPLAY_WANTED_ON: Final = "Photo Wall wants it on. Switch it on with its own button or remote."
DISPLAY_OTHER_INPUT: Final = "Choose this Node's input with the display's own remote."


# On and off (central/console/src/powerWords.json `power`), and what only this page says of it.
ALL_OFF: Final = "All off"
ALL_ON: Final = "All on"
RESUME: Final = "Resume schedule"
HELD_UNTIL: Final = "Held {power} until "
YOU_RESUME: Final = "you resume"
BY_SCHEDULE: Final = "On and off by the schedule."
HELD_NO_END: Final = "Held {power}. This Pi's clock was not set when it was pressed, so Central says until when, once it hears of it."
RESUME_WAITS: Final = "Resume schedule was pressed. This Pi's clock is not set, so it waits for that or for Central."
NOT_HEARD: Final = "Central has not heard of the last press yet. It counts here meanwhile."
WHOSE_BUTTONS: Final = "For this Pi's Frames only. Anyone on your home network can press these."
NOT_DONE: Final = "This Pi could not do that just now. Go back and try again."


def port_name(output_id: str) -> str:
    """"HDMI-A-1" is "HDMI 1" (the console's health.js `portName`)."""
    kind, _, number = output_id.rpartition("-")
    return f"HDMI {number}" if kind.startswith("HDMI-") and number.isdigit() else output_id
