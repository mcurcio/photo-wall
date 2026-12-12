"""What the display controller must still know of each HDMI port when it starts again with Weston: since
when its picture is due and since when nothing has been drawn on it (so a Weston crash does not hide a
card for two minutes), and which displays leave their port when they are switched off."""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from appliance.display_host.layer_states import PortTimes
from contracts.node_output import DisplayIdentity

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class KeptPorts:
    times: Mapping[str, PortTimes] = field(default_factory=dict)     # by output id; a port with none is absent
    drops_signal: frozenset[DisplayIdentity] = frozenset()           # displays seen to leave when switched off


class PortMemory(Protocol):
    def load(self) -> KeptPorts: ...      # nothing known: KeptPorts()

    def save(self, kept: KeptPorts) -> None: ...


class FilePortMemory:
    """`PortMemory` as one small JSON file in `directory` (display_paths.CONTROLLER_STATE, beside
    picture.FileAppliedPictures: it outlives the controller's restarts, not a reboot, as the boot clock
    its times are on). A file that is missing or does not read is "nothing known"; a failed write is
    logged."""

    def __init__(self, directory: Path) -> None:
        self._path = directory / "ports.json"

    def load(self) -> KeptPorts:
        try:
            document = json.loads(self._path.read_text())
            times = {output_id: PortTimes(**kept) for output_id, kept in document["times"].items()}
            if not all(value is None or (type(value) is int and value >= 0)
                       for kept in times.values() for value in (kept.due_ms, kept.nothing_ms)):
                raise ValueError("port_times")
            return KeptPorts(times, frozenset(DisplayIdentity(**one) for one in document["drops_signal"]))
        except FileNotFoundError:
            return KeptPorts()
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            log.warning("ports: what was kept does not read; starting without it", exc_info=True)
            return KeptPorts()

    def save(self, kept: KeptPorts) -> None:
        partial = self._path.with_suffix(".partial")
        try:
            partial.write_text(json.dumps({
                "times": {output_id: asdict(times) for output_id, times in kept.times.items()},
                "drops_signal": sorted((asdict(one) for one in kept.drops_signal), key=json.dumps)}))
            os.replace(partial, self._path)
        except OSError:
            log.warning("ports: could not keep their times", exc_info=True)


__all__ = ["FilePortMemory", "KeptPorts", "PortMemory"]
