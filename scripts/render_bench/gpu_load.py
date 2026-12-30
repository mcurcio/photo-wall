"""How busy the Pi's GPU is, for the bench's runs. Read-only."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

GPU_STATS: Final = Path("/sys/devices/platform/axi/1002000000.v3d/gpu_stats")   # bench T2


def gpu_busy() -> Callable[[], float]:
    """The GPU's busy share since the last call (v3d gpu_stats: each queue's timestamp and runtime,
    in ns). OSError when the counters cannot be read: a run blind to the GPU cannot pass."""
    def read() -> tuple[int, int]:
        stamp = runtime = 0
        for line in GPU_STATS.read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) == 4:
                stamp, runtime = int(fields[1]), runtime + int(fields[3])
        if not stamp:
            raise OSError("gpu_stats")
        return stamp, runtime

    last = read()

    def busy() -> float:
        nonlocal last
        now = read()
        span = now[0] - last[0]
        share = (now[1] - last[1]) / span if span > 0 else 0.0
        last = now
        return share

    return busy


__all__ = ["gpu_busy"]
