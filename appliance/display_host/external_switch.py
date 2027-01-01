"""The asks this Node makes of an external controller (decision 0065), and what came of each. Pure bookkeeping, no
I/O but `state`: the power controller (output_power.py) decides when to ask and calls this under its own lock.

Rules this module owns (one home each):
- **One ask per port, the newest.** A new one takes the old one's place, and an answer to an older one settles nothing.
- **What an answer comes to:** the switch followed or it did not. An ask nobody answered within ANSWER_SECONDS counts
  as one that got no answer, so it is said; it still stands, and a later answer settles it again.
- **What is stated:** every port asked of, with the newest word on its switch, each time either changes; and nothing
  asked, from the start, so a reader knows this Node has the method.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from contracts.node_output import Power
from contracts.node_switch import PowerAsk, PowerSwitches, SwitchedPort, SwitchSaid

ANSWER_SECONDS: Final = 60.0     # Galleria looks every 5 s and gives a switch 30 s to read as asked


@dataclass(frozen=True, slots=True)
class Outcome:
    """An ask settled. `followed` False: the switch did not follow, or nobody answered. `reads`: what the switch last
    read (None: it never said)."""
    output_id: str
    power: Power
    followed: bool
    reads: Power | None
    elapsed_ms: int


@dataclass(slots=True)
class _Asked:
    ask: PowerAsk
    at: float
    said: SwitchSaid | None
    followed: bool | None = None      # None: not settled


class ExternalSwitches:
    def __init__(self, state: Callable[[PowerSwitches], None]) -> None:
        self._state = state
        self._asked: dict[str, _Asked] = {}
        self._put()

    def ask(self, output_id: str, power: Power, now: float) -> None:
        """Ask for `power` at the monotonic second `now`, whatever the switch reads: its reading may be old."""
        before = self._asked.get(output_id)
        self._asked[output_id] = _Asked(PowerAsk(id=uuid.uuid4(), wanted=power), now,
                                        None if before is None else before.said)
        self._put()

    def asked(self, output_id: str) -> Power | None:
        """What was last asked for on the port (None: nothing)."""
        asked = self._asked.get(output_id)
        return None if asked is None else asked.ask.wanted

    def awaiting(self, output_id: str) -> bool:
        asked = self._asked.get(output_id)
        return asked is not None and asked.followed is None

    def forget(self, output_id: str) -> None:
        """Nothing is asked of the port's switch any more."""
        if self._asked.pop(output_id, None) is not None:
            self._put()

    def hear(self, said: SwitchSaid, now: float) -> Outcome | None:
        """The controller's newest word on a port; what it settles, if anything. A port nothing was asked of: nothing."""
        asked = self._asked.get(said.output_id)
        if asked is None:
            return None
        if said != asked.said:
            asked.said = said
            self._put()
        answered = said.answered
        if answered is None or answered.ask != asked.ask.id or answered.followed == asked.followed:
            return None
        asked.followed = answered.followed
        return self._outcome(said.output_id, asked, now)

    def overdue(self, now: float) -> tuple[Outcome, ...]:
        """The asks that have now waited ANSWER_SECONDS, each once."""
        late = [(output_id, asked) for output_id, asked in self._asked.items()
                if asked.followed is None and now - asked.at >= ANSWER_SECONDS]
        for _output_id, asked in late:
            asked.followed = False
        return tuple(self._outcome(output_id, asked, now) for output_id, asked in late)

    @staticmethod
    def _outcome(output_id: str, asked: _Asked, now: float) -> Outcome:
        return Outcome(output_id, asked.ask.wanted, asked.followed is True, None if asked.said is None else asked.said.reads,
                       max(0, round((now - asked.at) * 1000)))

    def _put(self) -> None:
        self._state(PowerSwitches(ports=tuple(
            SwitchedPort(output_id=output_id, ask=asked.ask, said=asked.said)
            for output_id, asked in sorted(self._asked.items()))))


__all__ = ["ANSWER_SECONDS", "ExternalSwitches", "Outcome"]
