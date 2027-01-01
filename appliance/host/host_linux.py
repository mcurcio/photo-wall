"""Independent standard-library Linux host observation and reboot adapters."""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import struct
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final

from appliance.kernel.capacity import SLICE_NAMES, cgroup_path, memory_controller_present
from appliance.kernel.clock import (  # noqa: F401
    WallClockState,
    boot_id,
    boottime_ms,
    wall_clock_state,
)
from contracts.node_host_facts import valid_fact

# The firmware's throttle flags (console DDD §63): bits 0-3 hold now, bits 16-19 are sticky,
# set since boot or since another firmware reader last cleared them, so "occurred" not "since boot".
_THROTTLE_FLAGS = (("under_voltage", 0), ("frequency_capped", 1), ("throttled", 2),
                   ("soft_temperature_limit", 3))
# The cgroups HostCore measures (metric suffix = memory line, its cgroup directory from the line
# table): every slice of the table, and Weston's own service inside the base slice. HostCore's own
# slice and the display service have no OOM-kill row. METRIC_FAMILIES (contracts/node_observation.py)
# holds room for exactly these (tests/test_node_metric_families.py). Each has its processor time too.
_SLICES = tuple((name, cgroup_path(name)) for name in (*SLICE_NAMES, "display"))
_OOM_SLICES = tuple(name for name in SLICE_NAMES if name != "hostcore")
# An OOM-kill count is cumulative, so it reads a slice, which PID1 never recreates while it runs;
# a unit's own cgroup is new at every restart and would read 0 after the kill (erratum E-E3C-S5-3).
if any("/" in cgroup_path(name) or not cgroup_path(name).endswith(".slice") for name in _OOM_SLICES):
    raise ValueError("oom_row_not_a_slice")


# The Pi 5's GPU, its queues' counters (a line each: name, timestamp, jobs, runtime in ns).
GPU_STATS: Final = Path("devices/platform/axi/1002000000.v3d/gpu_stats")


WDIOF_CARDRESET = 0x20  # linux/watchdog.h: "Card previously reset the CPU"
WATCHDOG_BOOTSTATUS = Path("/sys/class/watchdog/watchdog0/bootstatus")


def _sysfs_int(path: Path) -> int | None:
    try:
        return int(path.read_text().strip(), 0)
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def reset_cause(path: Path = WATCHDOG_BOOTSTATUS) -> str | None:
    """Why this boot began, from the hardware watchdog's `bootstatus` (issue #125): "watchdog" when
    its WDIOF_CARDRESET bit is set, "other" for another value, None when it is missing or
    unreadable. A driver whose `options` (beside it) does not offer WDIOF_CARDRESET can never set
    that bit (the watchdog API reports only what `options` names), so its bootstatus reads None,
    never "other": the Pi 5's bcm2835-wdt is one (options 0x8180, bootstatus always 0; read on the
    test Pi 75628d0c, 2026-10-23)."""
    status = _sysfs_int(path)
    if status is None:
        return None
    options = _sysfs_int(path.with_name("options"))
    if options is not None and not options & WDIOF_CARDRESET:
        return None
    return "watchdog" if status & WDIOF_CARDRESET else "other"


def node_kind(proc: Path = Path("/proc")) -> str | None:
    """What kind of hardware the Node is, in its own words ("Raspberry Pi 5"): the device tree's model
    before its board and revision, at most 64 characters; None when it does not say."""
    try:
        model = (proc / "device-tree/model").read_text().strip("\0 \n")
    except (OSError, UnicodeDecodeError):
        return None
    return re.split(r" Model | Rev ", model, maxsplit=1)[0].strip()[:64] or None


class LinuxHostSampler:
    """`sample` and `throttling` read only /proc and /sys (no subprocess or netlink; the unit
    refuses netlink); a value that cannot be read is omitted, never sent as zero; each name
    is emitted once."""

    def __init__(self, proc: Path = Path("/proc"), filesystem: Path = Path("/run"),
                 sys: Path = Path("/sys"),
                 wall_clock: Callable[[], WallClockState | None] = wall_clock_state):
        self.proc, self.filesystem, self.sys = proc, filesystem, sys
        self.wall_clock = wall_clock
        self._cpu: tuple[int, int] | None = None  # (idle, total) jiffies at the previous sample

    def _soc_temperature(self) -> tuple:
        """Thermal zone 0 in celsius, one decimal; no row when unreadable, never zero."""
        try:
            millidegrees = int((self.sys / "class/thermal/thermal_zone0/temp").read_text().strip())
        except (OSError, ValueError):
            return ()
        return (("soc_temperature", round(millidegrees / 1000, 1), "celsius"),)

    def _cpu_busy(self) -> tuple:
        """100 x (1 - delta idle / delta total) of /proc/stat's aggregate line since this
        process's previous sample, idle including iowait; none on the first sample."""
        try:
            fields = (self.proc / "stat").read_text().splitlines()[0].split()
            if fields[0] != "cpu":
                raise ValueError("cpu_line")
            # user nice system idle iowait irq softirq steal; guest time is already in user/nice.
            jiffies = [int(value) for value in fields[1:9]]
        except (OSError, ValueError, IndexError):
            self._cpu = None
            return ()
        current, previous = (jiffies[3] + jiffies[4], sum(jiffies)), self._cpu
        self._cpu = current
        if previous is None or current[1] <= previous[1]:
            return ()
        busy = 100 * (1 - (current[0] - previous[0]) / (current[1] - previous[1]))
        return (("cpu_busy", round(min(100.0, max(0.0, busy)), 1), "percent"),)

    def default_route_interface(self) -> str | None:
        """The interface carrying the lowest-metric up default route in /proc/net/route."""
        best = None
        try:
            rows = (self.proc / "net/route").read_text().splitlines()[1:]
        except OSError:
            return None
        for row in rows:
            fields = row.split()
            try:
                if (len(fields) < 8 or fields[1] != "00000000" or fields[7] != "00000000"
                        or not int(fields[3], 16) & 1):  # RTF_UP
                    continue
                metric = int(fields[6])
            except ValueError:
                continue
            if fields[0] not in (".", "..") and "/" not in fields[0] and (best is None or metric < best[0]):
                best = (metric, fields[0])
        return None if best is None else best[1]

    def _routes(self, interface: str) -> list:
        """`interface`'s own non-default routes in /proc/net/route as IPv4 networks. The kernel
        prints destination and mask in host byte order, so they unpack natively."""
        networks = []
        try:
            rows = (self.proc / "net/route").read_text().splitlines()[1:]
        except OSError:
            return networks
        for row in rows:
            fields = row.split()
            try:
                if len(fields) < 8 or fields[0] != interface or int(fields[7], 16) == 0:
                    continue
                destination, mask = (socket.inet_ntoa(struct.pack("=I", int(fields[index], 16)))
                                     for index in (1, 7))
                networks.append(ipaddress.IPv4Network(f"{destination}/{mask}", strict=False))
            except (ValueError, struct.error):
                continue
        return networks

    def _local_addresses(self) -> set:
        """Every `/32 host LOCAL` leaf of /proc/net/fib_trie (its Main and Local tables repeat
        them, so a set)."""
        found, leaf = set(), None
        try:
            lines = (self.proc / "net/fib_trie").read_text().splitlines()
        except OSError:
            return found
        for line in lines:
            text = line.strip()
            if text.startswith("|-- "):
                leaf = text[4:].strip()
            elif text.split() == ["/32", "host", "LOCAL"] and leaf is not None:
                try:
                    found.add(ipaddress.IPv4Address(leaf))
                except ValueError:
                    continue
        return found

    def _address(self, interface: str) -> str | None:
        """The interface's one local address inside one of its own routes, or None for zero
        or several."""
        networks = self._routes(interface)
        candidates = [address for address in self._local_addresses()
                      if any(address in network for network in networks)]
        return str(candidates[0]) if len(candidates) == 1 else None

    def facts(self) -> dict:
        """The host facts record's values (console DDD §63, G13): the kernel release, the
        default-route interface, its operstate and its address, and the kernel's verdict on the
        wall clock. None for each field that cannot be read or is not well formed by the
        contract's rule."""
        def read(path: Path) -> str | None:
            try:
                return path.read_text().strip()
            except (OSError, UnicodeDecodeError):
                return None
        interface = self.default_route_interface()
        values = {"kernel_release": read(self.proc / "sys/kernel/osrelease"), "interface": interface,
                  "link_state": None, "address": None, "wall_clock": self.wall_clock()}
        if valid_fact("interface", interface) and interface is not None:
            values["link_state"] = read(self.sys / "class/net" / interface / "operstate")
            values["address"] = self._address(interface)
        return {name: value if valid_fact(name, value) else None for name, value in values.items()}

    def _link_speed(self) -> tuple:
        """The default-route interface's `speed`; none when unreadable or negative (no link)."""
        interface = self.default_route_interface()
        if interface is None:
            return ()
        try:
            speed = int((self.sys / "class/net" / interface / "speed").read_text().strip())
        except (OSError, ValueError):
            return ()
        return () if speed < 0 else (("link_speed", speed, "megabits_per_second"),)

    def throttling(self) -> tuple:
        """The eight firmware flags from the Raspberry Pi firmware driver's `get_throttled`
        attribute (hex), source `firmware`; () when it is not readable."""
        for path in sorted((self.sys / "devices/platform").glob("*/*:firmware/get_throttled")):
            try:
                flags = int(path.read_text().strip(), 16)
            except (OSError, ValueError):
                return ()
            if flags < 0:
                return ()
            return tuple((f"{name}_{when}", (flags >> (bit + shift)) & 1, "boolean", "firmware")
                         for when, shift in (("now", 0), ("occurred", 16))
                         for name, bit in _THROTTLE_FLAGS)
        return ()

    def sample(self) -> tuple:
        memory = {}
        for line in (self.proc / "meminfo").read_text().splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[2] == "kB":
                memory[fields[0].rstrip(":")] = int(fields[1]) * 1024
        load = float((self.proc / "loadavg").read_text().split()[0])
        disk = os.statvfs(self.filesystem)
        metrics = (("uptime", boottime_ms() / 1000, "seconds"),
                ("load_1m", load, "tasks"),
                ("memory_total", memory["MemTotal"], "bytes"),
                ("memory_available", memory["MemAvailable"], "bytes"),
                ("runtime_available", disk.f_bavail * disk.f_frsize, "bytes"))
        return metrics + self._soc_temperature() + self._cpu_busy() + self._link_speed()

    def memory_rows(self) -> tuple:
        """Memory controller presence, the CMA pool, and per slice the cgroup's peak bytes
        (only with the controller) and OOM kills; a row whose file cannot be read is omitted."""
        cgroup = self.sys / "fs/cgroup"
        present = memory_controller_present(cgroup / "cgroup.controllers")
        rows = [("memcg_present", int(present), "boolean", "cgroup")]
        try:
            meminfo = {fields[0].rstrip(":"): int(fields[1]) * 1024
                       for fields in (line.split() for line in (self.proc / "meminfo").read_text().splitlines())
                       if len(fields) == 3 and fields[2] == "kB" and fields[0] in ("CmaTotal:", "CmaFree:")}
        except (OSError, ValueError):
            meminfo = {}
        rows.extend((name, meminfo[key], "bytes") for name, key in (("cma_total", "CmaTotal"), ("cma_free", "CmaFree"))
                    if key in meminfo)
        for name, slice_name in _SLICES:
            if present:
                try:
                    rows.append((f"memory_peak:{name}", int((cgroup / slice_name / "memory.peak").read_text().strip()),
                                 "bytes", "cgroup"))
                except (OSError, ValueError):
                    pass
            if name in _OOM_SLICES:
                try:
                    events = dict(line.split() for line in (cgroup / slice_name / "memory.events").read_text().splitlines()
                                  if len(line.split()) == 2)
                    rows.append((f"oom_kill:{name}", int(events["oom_kill"]), "count", "cgroup"))
                except (OSError, ValueError, KeyError):
                    pass
        return tuple(rows)

    def work_rows(self) -> tuple:
        """The seconds of work since the boot: of the processor's cores together, for the whole machine
        (`all`) and per cgroup of `_SLICES`; and of the GPU, per queue. A restarted display service
        counts from zero. A row whose file cannot be read is omitted."""
        cgroup, rows = self.sys / "fs/cgroup", []
        for name, directory in (("all", "."), *_SLICES):
            try:
                used = dict(line.split() for line in (cgroup / directory / "cpu.stat").read_text().splitlines()
                            if len(line.split()) == 2)["usage_usec"]
                rows.append((f"cpu_seconds:{name}", int(used) / 1e6, "seconds", "cgroup"))
            except (OSError, ValueError, KeyError):
                pass
        try:
            queues = [line.split() for line in (self.sys / GPU_STATS).read_text().splitlines()[1:]]
            rows.extend((f"gpu_seconds:{queue[0]}", int(queue[3]) / 1e9, "seconds", "v3d")
                        for queue in queues if len(queue) == 4)
        except (OSError, ValueError):
            pass
        return tuple(rows)


class SystemdRebootDriver:
    """Request PID1 reboot, then observe stopping state; never completed-boot evidence."""

    def initiate(self) -> bool:
        result = subprocess.run(["/usr/bin/systemctl", "--no-block", "reboot"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=5, check=False,
                                env={"PATH": "/usr/sbin:/usr/bin", "LANG": "C"})
        if result.returncode != 0:
            return False
        # Job submission alone is admission. Only the separate PID1 state read
        # supports an initiation fact; service death/timeout remains unknown.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            state = subprocess.run(["/usr/bin/systemctl", "show", "--property=SystemState", "--value"],
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=1, check=False,
                                   env={"PATH": "/usr/bin", "LANG": "C"})
            if state.returncode == 0 and state.stdout.strip() == "stopping":
                return True
            time.sleep(0.05)
        return False
