"""Which card each HDMI port's screen shows (decision 0038, step 5). Pure: no I/O, no clock of its own.

It judges no layer and keeps no window. The Player's statement comes whole on every page of the app
broker's feed (appliance/kernel/app_facts.py PLAYER_STATED), the ports' on every page of the display
controller's (appliance/display_host/layer_statements.py): what the two programs also state on the
Node's bus, taken from them directly, so the card is the same with the bus stopped and Central away.
`nothing_drawn` and `shown_on_the_wall` (contracts/fault_order.py) choose among them, as Central's
reader does for a Frame's cause, so the two never disagree.

A connected port's screen shows its card, or nothing: line 1 `"{household line} · since {HH:MM}"`, the
time its statement says it began, on the Node's wall clock in its local zone (`evidence_wall_s`,
`card_time`); line 2 `"{code} · Output {output}"`. A code whose statement does not say since when shows
the first time this chooser saw it. The serial (one counter) rises whenever a port's lines change.
"""
from __future__ import annotations

import datetime
from collections.abc import Mapping
from dataclasses import dataclass

from appliance.display_host.overlay.instruction import (
    MAX_TEXT,
    OverlayInstruction,
    PresentedReport,
)
from appliance.kernel.app_facts import PlayerStated
from contracts.fault_order import (
    FrameSays,
    NothingDrawn,
    PlayerSays,
    PortSays,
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
from contracts.node_faults import Fault

MAX_PORTS = 64  # a snapshot naming more ports is refused (a Node states 4)
_PORT_FIELDS = {"output_id", "connection", "picture", "why_nothing", "due_ms", "nothing_ms"}


@dataclass(frozen=True, slots=True)
class Presented:
    """The newest instruction the overlay client said it presented on a port's screen."""
    output: str
    serial: int
    at_ms: int


def evidence_wall_s(since_ms: int, now_ms: int, wall_ms: int) -> int:
    """PURE. The Node's wall-clock second of the boot clock's `since_ms`, given that the boot clock
    reads `now_ms` while the wall clock reads `wall_ms`. Only the boot clock's own interval is used;
    the wall clock is read once, now."""
    return (wall_ms - (now_ms - since_ms)) // 1000


def card_time(wall_s: int, zone: datetime.tzinfo) -> str:
    """PURE. `wall_s` (seconds since the epoch) as the card shows it in `zone`: "HH:MM"."""
    return datetime.datetime.fromtimestamp(wall_s, zone).strftime("%H:%M")


def _time(value: object) -> int | None:
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError
    return value


def port_words(snapshot: object) -> dict[str, PortSays[int]]:
    """What each port says in the display controller's snapshot, by output id;
    ValueError("display_snapshot") for anything else."""
    try:
        if type(snapshot) is not list or len(snapshot) > MAX_PORTS:
            raise ValueError
        ports: dict[str, PortSays[int]] = {}
        for entry in snapshot:
            if type(entry) is not dict or set(entry) != _PORT_FIELDS:
                raise ValueError
            name, why = entry["output_id"], entry["why_nothing"]
            if type(name) is not str or not 0 < len(name) <= MAX_TEXT or name in ports:
                raise ValueError
            ports[name] = PortSays(PortConnection(entry["connection"]), PortPicture(entry["picture"]),
                                   None if why is None else PortReason(why), _time(entry["due_ms"]),
                                   _time(entry["nothing_ms"]))
        return ports
    except ValueError:
        raise ValueError("display_snapshot") from None


class CardChooser:
    """Which card each port's screen shows, from what the Player and the ports say on this Node."""

    def __init__(self, catalogue: Mapping[str, Fault]) -> None:
        if not all(isinstance(fault, Fault) and fault.code == code for code, fault in catalogue.items()):
            raise ValueError("fault_catalogue")
        self._catalogue = catalogue
        self._player: PlayerSays[int] | None = None                  # None: not stated yet
        self._frames: dict[str, FrameSays[int]] = {}
        self._ports: dict[str, PortSays[int]] = {}
        self._first_seen: dict[str, tuple[str, int]] = {}            # by port: its card's code, first seen at
        self._projected: dict[str, OverlayInstruction] = {}          # the last instruction per port
        self._serial = 0
        self._presented: dict[str, Presented] = {}

    def player(self, stated: PlayerStated) -> None:
        """The Player as the broker states it now (`app_facts.player_stated` checked it)."""
        self._player = PlayerSays(
            PlayerWord(stated["state"]), None if stated["why"] is None else PlayerStopped(stated["why"]),
            tuple(PlayerNote(note) for note in stated["notes"]), stated["since_ms"])
        self._frames = {frame["output"]: FrameSays(PlayerReason(frame["reason"]), frame["since_ms"])
                        for frame in stated["frames"]}

    def ports(self, snapshot: object) -> None:
        """The ports as the display controller states them now; they replace the ones held.
        ValueError("display_snapshot"): nothing changed."""
        self._ports = port_words(snapshot)

    def cards(self) -> Mapping[str, NothingDrawn[int] | None]:
        """Each connected port's card, by output id; None: its screen shows none."""
        return {name: shown_on_the_wall(nothing_drawn(self._player, port, self._frames.get(name)))
                for name, port in sorted(self._ports.items()) if port.connection is PortConnection.CONNECTED}

    def instructions(self, now_ms: int, *, wall_ms: int,
                     zone: datetime.tzinfo = datetime.timezone.utc) -> tuple[OverlayInstruction, ...]:
        """The overlay's instruction for each connected port; a port keeps its serial while its lines
        are unchanged. `wall_ms` is the Node's wall clock read with `now_ms`, `zone` its local zone."""
        projected: dict[str, OverlayInstruction] = {}
        first_seen: dict[str, tuple[str, int]] = {}
        for name, card in self.cards().items():
            lines = ("", "")
            if card is not None and card.code is not None:
                seen = self._first_seen.get(name)
                first_seen[name] = seen = seen if seen is not None and seen[0] == card.code else (card.code, now_ms)
                since = seen[1] if card.since is None else min(card.since, now_ms)
                shown = card_time(evidence_wall_s(since, now_ms, wall_ms), zone)
                lines = (f"{self._catalogue[card.code].household_line} · since {shown}"[:MAX_TEXT],
                         f"{card.code} · Output {name}"[:MAX_TEXT])
            held = self._projected.get(name)
            if held is None or held.lines != lines:
                self._serial += 1
                held = OverlayInstruction(name, self._serial, lines != ("", ""), lines)
            projected[name] = held
        self._projected, self._first_seen = projected, first_seen
        self._presented = {name: one for name, one in self._presented.items() if name in projected}
        return tuple(projected.values())

    def presented(self, report: PresentedReport, now_ms: int) -> bool:
        """The overlay client presented `serial` on a port's screen: kept once, if this chooser
        projected that serial (or a later one) there."""
        instruction, last = self._projected.get(report.output), self._presented.get(report.output)
        if (instruction is None or report.serial > instruction.serial
                or (last is not None and last.serial >= report.serial)):
            return False
        self._presented[report.output] = Presented(report.output, report.serial, now_ms)
        return True

    def status(self, now_ms: int) -> dict:
        """The chooser's part of the `status` answer (JSON-native values only): each connected port's
        card, whose statement and which word it names and since when on the boot clock (None: that
        statement does not say); what the overlay client last presented, and how long ago."""
        return {"ports": [{"output": name, **({"card": None, "layer": None, "reason": None, "since_ms": None}
                                              if card is None else
                                              {"card": card.code, "layer": card.layer.value,
                                               "reason": None if card.reason is None else card.reason.value,
                                               "since_ms": card.since})} for name, card in self.cards().items()],
                "presented": [{"output": one.output, "serial": one.serial, "age_ms": now_ms - one.at_ms}
                              for _name, one in sorted(self._presented.items())]}


__all__ = ["MAX_PORTS", "CardChooser", "Presented", "card_time", "evidence_wall_s", "port_words"]
