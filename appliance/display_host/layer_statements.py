"""The display controller's two statements per HDMI port, the port's and its Display's (decision 0038,
step 5), worked out on the main loop's pass: the facts gathered from their owners, the rules
appliance/display_host/layer_states.py's. Both go to the bus (bus.BusLayerSink); the same port words go
to the feed snapshot, from which the card on the port's screen is chosen (appliance/health/cards.py),
so the card needs no bus.

Which ports: every HDMI connector the kernel lists, so one nothing was ever plugged into is stated
Disconnected, and any other Output once the compositor announces it. The compositor's word on the
connection counts where it has the Output; the kernel's where it does not."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Protocol

from appliance.display_host.domain import OutputState
from appliance.display_host.edid import DRM_ROOT
from appliance.display_host.handoff_cause import NotHandedOff
from appliance.display_host.layer_states import (
    DisplayFacts,
    PortFacts,
    PortTimes,
    display_state,
    port_says,
    port_state,
    port_times,
)
from appliance.display_host.port_memory import KeptPorts, PortMemory
from appliance.display_host.power_methods import connectors
from contracts.node_output import OUTPUT_IDS, OutputReport, Power
from contracts.node_ports import DisplayState, PortState
from contracts.since_clock import SinceClock


class LayerSink(Protocol):
    """Where the statements go (bus.BusLayerSink). Never blocks."""

    def put_port(self, state: PortState) -> None: ...

    def put_display(self, state: DisplayState) -> None: ...


class Displays(Protocol):
    """The power controller, as far as a port's statement reads it (output_power.OutputPowerController)."""

    def report(self, output_id: str) -> OutputReport | None: ...

    def display_facts(self, output_id: str) -> DisplayFacts: ...


class NotHandedOffs(Protocol):
    def not_handed_off(self, state: OutputState) -> NotHandedOff | None: ...     # handoff.Handoffs


class KernelPorts:
    """The Node's HDMI connectors as the kernel lists them under `drm_root`, found once: the
    controller starts after Weston, which needs them all."""

    def __init__(self, drm_root: Path = DRM_ROOT) -> None:
        self._connectors = {output_id: found for output_id in OUTPUT_IDS if (found := connectors(drm_root, output_id))}

    def __iter__(self) -> Iterator[str]:
        return iter(self._connectors)

    def connected(self, output_id: str) -> bool | None:
        """Whether a screen is on the port by the kernel's last look (reading it asks the screen
        nothing); None when it does not say."""
        words = set()
        for connector in self._connectors.get(output_id, ()):
            try:
                words.add((connector / "status").read_text().strip())
            except OSError:
                continue
        return True if "connected" in words else False if "disconnected" in words else None


class LayerStatements:
    """States every port and its Display (`settle`, on the main loop's thread alone). What must outlive
    the controller goes to `memory`, written only when it changes."""

    def __init__(self, *, kernel: KernelPorts, displays: Displays, handoffs: NotHandedOffs,
                 mode: Callable[[str], tuple[int, int] | None], sink: LayerSink, memory: PortMemory,
                 now_ms: Callable[[], int], wall_ms: Callable[[], int]) -> None:
        self._kernel, self._displays, self._handoffs, self._mode = kernel, displays, handoffs, mode
        self._sink, self._memory, self._now_ms = sink, memory, now_ms
        self._clock = SinceClock(running_ms=now_ms, wall_ms=wall_ms)
        self._kept: KeptPorts = memory.load()

    def settle(self, states: Iterable[OutputState]) -> list[dict]:
        """State each port and its Display as they are now, and answer the ports' part of the feed
        snapshot: what each says, its times on the Node's running clock (JSON-native values only)."""
        now = self._now_ms()
        times, drops, snapshot = dict(self._kept.times), set(self._kept.drops_signal), []
        for facts in self._ports({state.key.output_id: state for state in states}):
            output_id = facts.output_id
            times[output_id] = port_times(facts, times.get(output_id, PortTimes()), now)
            says = port_says(facts, times[output_id], now)
            self._sink.put_port(port_state(facts, says, self._clock))
            display = self._displays.display_facts(output_id)
            if display.drops_signal_when_off and display.identity is not None:
                drops.add(display.identity)
            self._sink.put_display(display_state(display, self._clock))
            snapshot.append({
                "output_id": output_id, "connection": says.connection.value, "picture": says.picture.value,
                "why_nothing": None if says.why_nothing is None else says.why_nothing.value,
                "due_ms": says.picture_due_since, "nothing_ms": says.nothing_since})
        kept = KeptPorts({output_id: one for output_id, one in times.items() if one != PortTimes()}, frozenset(drops))
        if kept != self._kept:
            self._kept = kept
            self._memory.save(kept)
        return snapshot

    def _ports(self, states: dict[str, OutputState]) -> Iterator[PortFacts]:
        for output_id in OUTPUT_IDS:
            state = states.get(output_id)
            if state is None:
                if output_id in self._kernel:
                    yield PortFacts(output_id, self._kernel.connected(output_id), None, drawn=False,
                                    off=self._off(output_id), not_handed_off=None)
                continue
            yield PortFacts(output_id, state.connected, self._mode(output_id),
                            drawn=state.admitted is not None and state.holding, off=self._off(output_id),
                            not_handed_off=self._handoffs.not_handed_off(state))

    def _off(self, output_id: str) -> bool:
        report = self._displays.report(output_id)
        return report is not None and report.in_force is not None and report.in_force.power is Power.OFF


__all__ = ["KernelPorts", "LayerSink", "LayerStatements"]
