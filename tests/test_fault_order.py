"""The one order of fault (contracts/fault_order.py): which statement explains a port with nothing on
it, and which of them the wall shows. The codes and their order are today's: the card and a Frame's
cause read the same whoever judges them (decision 0038, step 5)."""
from __future__ import annotations

import ast
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from contracts import fault_order
from contracts.fault_order import (
    FAULT_ORDER,
    FaultLayer,
    FrameSays,
    NothingDrawn,
    PlayerSays,
    PortSays,
    frame_cause,
    nothing_drawn,
    shown_on_the_wall,
)
from contracts.layers import (
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortConnection,
    PortPicture,
    PortReason,
)
from contracts.node_faults import FAULTS, PLAYER_REASON_CODES

RUNNING = PlayerSays(PlayerWord.RUNNING, None, (), None)
UNKNOWN = PortSays(PortConnection.CANT_TELL, PortPicture.CANT_TELL, None, None, None)


def port(why: PortReason | None = None, *, picture: PortPicture = PortPicture.NOTHING, due: int | None = 10,
         nothing: int | None = 20, connection: PortConnection = PortConnection.CONNECTED) -> PortSays[int]:
    return PortSays(connection, picture, why, due, nothing)


def wall(player, port, frame=None) -> tuple[str | None, int | None]:
    found = shown_on_the_wall(nothing_drawn(player, port, frame))
    return (None, None) if found is None else (found.code, found.since)


def test_the_order_is_node_player_port_display_then_the_frame() -> None:
    assert FAULT_ORDER == (FaultLayer.NODE, FaultLayer.PLAYER, FaultLayer.PORT, FaultLayer.DISPLAY, FaultLayer.FRAME)


@pytest.mark.parametrize(("player", "at", "frame", "shows"), [
    (RUNNING, port(), None, ("nothing_to_show", 20)),
    (RUNNING, port(PortReason.NO_FRAME_PLACED), None, ("no_frame_placed", 20)),
    (RUNNING, port(PortReason.NO_PLAYER), None, ("screen_not_told", 20)),
    (RUNNING, port(PortReason.OFF_ON_PURPOSE, due=None, nothing=None), None, (None, None)),
    (RUNNING, port(nothing=None), None, (None, None)),                              # not for the allowed time yet
    (RUNNING, port(PortReason.NO_PLAYER, due=None, nothing=None), None, (None, None)),
    (RUNNING, port(picture=PortPicture.DRAWN, nothing=None), None, (None, None)),
    (RUNNING, port(), FrameSays(PlayerReason.NO_TIME, 5), ("frame_no_time", 10)),    # the later of the two
    (RUNNING, port(), FrameSays(PlayerReason.NO_TIME, 15), ("frame_no_time", 15)),
    (RUNNING, port(due=None, nothing=None), FrameSays(PlayerReason.NO_TIME, 5), (None, None)),
    (RUNNING, port(PortReason.NO_PLAYER), FrameSays(PlayerReason.NO_TIME, 5), ("screen_not_told", 20)),
    (PlayerSays(PlayerWord.STOPPED, PlayerStopped.ENDED, (), 7), port(), None, ("app_absent", 7)),
    (PlayerSays(PlayerWord.STOPPED, PlayerStopped.COULD_NOT_START, (), None), port(), None, ("app_absent", None)),
    # Not prepared is the Node's to state: the wall shows the port's reason, as it always did.
    (PlayerSays(PlayerWord.STOPPED, PlayerStopped.NOT_PREPARED, (), 7), port(PortReason.NO_PLAYER), None,
     ("screen_not_told", 20)),
    # A frozen Player's last picture still stands: the card says so all the same.
    (PlayerSays(PlayerWord.NOT_RESPONDING, None, (), 7), port(picture=PortPicture.DRAWN, nothing=None), None,
     ("app_unresponsive", 7)),
    (PlayerSays(PlayerWord.NOT_RESPONDING, None, (PlayerNote.OUT_OF_OPEN_FILES,), 7), port(), None,
     ("app_unresponsive", 7)),
    (PlayerSays(PlayerWord.RUNNING, None, (PlayerNote.OUT_OF_OPEN_FILES,), 7), port(),
     FrameSays(PlayerReason.PHOTO_NOT_ARRIVED, 5), ("app_descriptor_limit", 7)),
    (PlayerSays(PlayerWord.RUNNING, None, (PlayerNote.CANNOT_DRAW,), None), port(),
     FrameSays(PlayerReason.PLAYER_CANNOT_DRAW, 5), ("frame_no_renderer", 10)),
    (PlayerSays(PlayerWord.RUNNING, None, (PlayerNote.LOW_ON_OPEN_FILES, PlayerNote.NO_GRAPHICS_PROCESSOR), None),
     port(picture=PortPicture.DRAWN, nothing=None), None, (None, None)),
    (PlayerSays(PlayerWord.STARTING_UP, None, (), None), port(nothing=None), None, (None, None)),
    # What the last run said of the Frame is not the new one's: it counts only while the Player runs.
    # The Player is the explanation then, so nobody is said to know why; a reason the port gives still stands.
    (PlayerSays(PlayerWord.STARTING_UP, None, (), None), port(), FrameSays(PlayerReason.NO_TIME, 5), (None, None)),
    (PlayerSays(PlayerWord.STARTING_UP, None, (), None), port(PortReason.NO_PLAYER), None, ("screen_not_told", 20)),
    (PlayerSays(PlayerWord.CANT_TELL, None, (), None), port(nothing=None), FrameSays(PlayerReason.NO_TIME, 5),
     (None, None)),
    (None, port(), FrameSays(PlayerReason.NO_TIME, 5), ("nothing_to_show", 20)),
    (None, port(), None, ("nothing_to_show", 20)),
])
def test_what_the_wall_shows(player, at, frame, shows) -> None:
    assert wall(player, at, frame) == shows


@pytest.mark.parametrize("player", [RUNNING, PlayerSays(PlayerWord.STOPPED, PlayerStopped.ENDED, (), 7)])
@pytest.mark.parametrize("at", [None, port(connection=PortConnection.DISCONNECTED),
                                replace(UNKNOWN, connection=PortConnection.DISCONNECTED)])
def test_a_port_not_stated_or_disconnected_shows_nothing(player, at) -> None:
    assert nothing_drawn(player, at, FrameSays(PlayerReason.NO_PLAN, 1)) == ()


@pytest.mark.parametrize(("player", "shows"), [
    (RUNNING, (None, None)), (None, (None, None)),
    (PlayerSays(PlayerWord.STARTING_UP, None, (), None), (None, None)),
    (PlayerSays(PlayerWord.STOPPED, PlayerStopped.ENDED, (), 7), ("app_absent", 7)),
    (PlayerSays(PlayerWord.NOT_RESPONDING, None, (), 7), ("app_unresponsive", 7)),
])
def test_a_dead_player_is_the_cause_also_while_nobody_speaks_for_the_port(player, shows) -> None:
    """The display controller is down: the port says nothing, and the Player's own word still stands."""
    assert wall(player, UNKNOWN, FrameSays(PlayerReason.NO_PLAN, 1)) == shows


def test_a_frames_cause_is_the_cards_but_for_a_player_starting_up() -> None:
    """Home's words wait for N3: until then a Frame there reads what it read (decision 0038, step 7)."""
    found = nothing_drawn(PlayerSays(PlayerWord.STARTING_UP, None, (), None), port(), None)
    cause = frame_cause(found)
    assert cause is not None and cause.code == "nothing_to_show" and shown_on_the_wall(found) is None
    ended = nothing_drawn(PlayerSays(PlayerWord.STOPPED, PlayerStopped.ENDED, (), 7), port(), None)
    assert frame_cause(ended) == shown_on_the_wall(ended)


def test_the_first_explanation_may_be_one_the_wall_does_not_show_yet() -> None:
    starting = PlayerSays(PlayerWord.STARTING_UP, None, (), None)
    assert nothing_drawn(starting, port(PortReason.NO_PLAYER, due=None, nothing=None), None) == (
        NothingDrawn(FaultLayer.PLAYER, PlayerWord.STARTING_UP, None, None),
        NothingDrawn(FaultLayer.PORT, PortReason.NO_PLAYER, None, None))


def test_every_reason_of_the_player_has_a_card() -> None:
    assert set(PLAYER_REASON_CODES) == set(PlayerReason)
    for code in PLAYER_REASON_CODES.values():
        assert FAULTS[code].display_affecting


def test_the_order_needs_only_the_stdlib_and_contracts() -> None:
    """The health judge imports it, in its own small process."""
    tree = ast.parse(Path(fault_order.__file__).read_text(encoding="utf-8"))
    imported = {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    assert imported <= {"contracts", *sys.stdlib_module_names}
