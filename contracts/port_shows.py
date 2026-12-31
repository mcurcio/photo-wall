"""Why nothing is drawn on a Node's HDMI port, as a reader of the statements on its bus finds it
(decisions 0037, 0038 and 0055): what the Player, the port and the Player's Frame report state, put to
the one order of fault (contracts/fault_order.py), which the Node's card follows too. Pure. Read by a dark
Frame's cause (central/infra/frame_status_store.py), by the port's line on Hardware
(central/fleet/node_layers.py) and by the Pi's own page (appliance/page/view.py).

Nothing is judged here: which explanation comes first, and which of them the wall shows, are
fault_order's. The times are the statements' own set times, in whole seconds of the Node's clock:
shown and compared among themselves, never with another clock.
"""
from __future__ import annotations

from contracts.fault_order import (
    FaultLayer,
    FrameSays,
    NothingDrawn,
    PlayerSays,
    PortSays,
    nothing_drawn,
)
from contracts.layers import PortConnection, PortPicture
from contracts.node_output import decode_set_time
from contracts.node_player import PlayerState
from contracts.node_ports import PortState
from contracts.node_state import FrameReport


def _seconds(at: str | None) -> float | None:
    return None if at is None else float(decode_set_time(at))


def player_says(stated: PlayerState | None) -> PlayerSays[float] | None:
    if stated is None:
        return None
    return PlayerSays(word=stated.state, why_stopped=stated.why_stopped, notes=stated.notes,
                      wrong_since=_seconds(stated.wrong_since))


def port_says(stated: PortState | None) -> PortSays[float] | None:
    if stated is None:
        return None
    return PortSays(connection=stated.connection, picture=stated.picture, why_nothing=stated.why_nothing,
                    picture_due_since=_seconds(stated.picture_due_since), nothing_since=_seconds(stated.nothing_since))


def frame_says(report: FrameReport | None) -> FrameSays[float] | None:
    """None too for a Frame that is drawn, or for which the Player states no reason."""
    if report is None or report.not_drawn is None:
        return None
    return FrameSays(reason=report.not_drawn.reason, since=float(decode_set_time(report.not_drawn.since)))


def port_shows(player: PlayerState | None, port: PortState | None,
               frame: FrameReport | None) -> tuple[NothingDrawn[float], ...]:
    """Every explanation the three statements hold for `port`, in the one order of fault. `frame`: the
    Player's report of the Frame placed on the port (central/infra/frame_report_store.py `of`)."""
    return nothing_drawn(player_says(player), port_says(port), frame_says(frame))


def why_no_picture(player: PlayerState | None, port: PortState | None,
                   frame: FrameReport | None) -> NothingDrawn[float] | None:
    """Why there is no picture on `port`; None when it is not without one, or nothing is said of it. It is
    without one when it is not disconnected (an unplugged port's word says it all, and an unstated port has
    none) and it states that it draws nothing, or the Player states a reason for the Frame there. The
    Player draws a black ground where it has no photo, so the port alone reads drawn then. A fault that
    leaves the last picture standing is its own layer's word, never a reason here."""
    if port is None or port.connection is PortConnection.DISCONNECTED:
        return None
    found = port_shows(player, port, frame)
    if port.picture is not PortPicture.NOTHING and all(one.layer is not FaultLayer.FRAME for one in found):
        return None
    return found[0] if found else None


__all__ = ["frame_says", "player_says", "port_says", "port_shows", "why_no_picture"]
