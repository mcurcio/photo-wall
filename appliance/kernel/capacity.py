"""Diskless node storage admission, independent from app effect authority."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from contracts.node_link import NODE_BUS_MEMORY_MAX

MIB = 1024**2
GIB = 1024**3
EMERGENCY_HEADROOM = 512 * MIB
STORE = Path("/run/photo-wall-node-storage")
# The image pool (E2c): one sealed squashfs image per staged root, `<sha256>.squashfs`.
ROOT_IMAGES: Final = STORE / "root-images"
MEMINFO = Path("/proc/meminfo")
CONTROLLERS = Path("/sys/fs/cgroup/cgroup.controllers")


@dataclass(frozen=True)
class DeviceClass:
    """A board's memory class, chosen once from MemTotal: the smallest MemTotal it admits
    (below the nominal size, for kernel-reserved memory) and the node store it may mount."""

    name: str
    min_total_bytes: int
    store_bytes: int

    def __post_init__(self) -> None:
        if not (isinstance(self.name, str) and self.name
                and all(type(value) is int for value in (self.min_total_bytes, self.store_bytes))
                and 0 < self.store_bytes < self.min_total_bytes):
            raise ValueError("device_class_invalid")


# --- the memory line table (design-r3 §2.4) ---------------------------------------------------
# One line per memory consumer on the smallest device class. Every program slice and unit
# MemoryMax= equals its line (bound by tests/node/apps/test_memory_lines.py); a line with a
# reading follows the rule, checked when the line is built, so a wrong cap fails at import.

MEMORY_ROUND: Final = 32 * MIB

# What a capture costs Weston (`--debug`, weston-screenshooter, weston_capture_v1's framebuffer
# source): its GL renderer reads the Output into a pixel buffer object and copies it into the
# client's shared-memory buffer, whose pages Weston's copy touches first, so all of it is charged
# to Weston's cgroup and kept by Mesa's buffer cache afterwards (no growth on later captures).
# Measured on the fireplace Pi (2026-10-28, a headless GL Weston in its own transient unit): three
# times the Output's 4-byte pixels (1920 x 1080: +24 MB peak; 3840 x 2160: +98 MB). The line holds
# CAPTURE_PIXELS of Output, the largest mode the Pi 5's HDMI drives (4096 x 2160), and the shell
# refuses any capture past it: one capturing client at a time, at most CAPTURE_PIXELS in its life
# (appliance/display_host/native/shell.c `capture_ask`, its `#define CAPTURE_PIXELS` bound to this
# one by tests/node/apps/test_memory_lines.py), so every lit Output captured at once, or a second
# client's capture, never passes the line
# (docs/display-host-backend.md#seeing-what-the-compositor-shows).
CAPTURE_PIXELS: Final = 4096 * 2160
CAPTURE_BYTES: Final = 3 * 4 * CAPTURE_PIXELS


def cap_from_peak(peak_bytes: int, floor_bytes: int = 0) -> int:
    """floor + max(2 * peak, peak + 32 MiB), rounded up to MEMORY_ROUND (design-r3 §2.4 rule 3)."""
    raw = floor_bytes + max(2 * peak_bytes, peak_bytes + 32 * MIB)
    return -(-raw // MEMORY_ROUND) * MEMORY_ROUND


@dataclass(frozen=True, slots=True)
class MemoryLine:
    """One consumer's memory line. `basis` names the reading (M), spike (S) or estimate (E) the
    cap rests on; `peak_bytes` is the peak a measured cap follows; `floor_bytes` a configured
    budget the cap never goes below; `cgroup` the unit or slice file whose MemoryMax= is this
    line; `parent` the line of the slice that cgroup sits in."""

    name: str
    cap_bytes: int
    basis: str
    peak_bytes: int | None = None
    floor_bytes: int = 0
    cgroup: str | None = None
    parent: str | None = None

    def __post_init__(self) -> None:
        if self.cap_bytes < 1 or (self.peak_bytes is not None
                                  and self.cap_bytes != cap_from_peak(self.peak_bytes, self.floor_bytes)):
            raise ValueError("memory_line_invalid")


# The preparation slice's members (E2c): the images held on the store tmpfs, whose pages are
# charged to the slice that wrote them, the rest of the store, and the preparing processes.
_PREPARATION_MEMBERS: Final = (
    MemoryLine("app-image", 320 * MIB, "M 288 (E2b image) + 32, rounded", parent="preparation"),
    MemoryLine("app-image-rollback", 320 * MIB, "the previous app image (design-r3 §5.2 rollback room)",
               parent="preparation"),
    MemoryLine("store-residue", 32 * MIB,
               "E: the store's debris and directories; 16 KiB pages",
               parent="preparation"),
    MemoryLine("preparation-process", 192 * MIB,
               "the import worker or the prepare one-shot: floor 96 + E 96 anon, kept from when the "
               "App Manager shared the slice (S4c-2b-ii; not re-measured)", floor_bytes=96 * MIB,
               parent="preparation"),
)

# The Player's media cache on a Node: every photo, video and LUT it holds, in RAM (tmpfs pages,
# charged to the app line). Central offers five minutes of layers ahead
# (central/coordination.py `horizon_seconds`), and the cache keeps each one's file until it has
# played, so it must hold those five minutes and the picture on screen. A photo is a few MB; a
# minute of 1080p video was 19 to 39 MB (the fireplace Pi, 2026-12-25), so 64 MiB held about three
# such videos and refused the rest until their turns had passed.
MEDIA_CACHE_BYTES: Final = 192 * MIB
# The Player's /tmp holds the media cache and what else it writes there (GStreamer's registry).
PLAYER_TMP_BYTES: Final = MEDIA_CACHE_BYTES + 64 * MIB

LINES: Final[tuple[MemoryLine, ...]] = (
    MemoryLine("kernel", 200 * MIB, "E: kernel, slab, page tables, PID1, journald, udev, systemd-timesyncd"),
    MemoryLine("cma", 64 * MIB, "E"),
    MemoryLine("base-image", 320 * MIB, "M 311, image size"),
    MemoryLine("overlay", 128 * MIB, "E use; the 512 MiB mount size is unchanged (§2.4 rule 6)"),
    MemoryLine("hostcore", 96 * MIB, "M 26 + S 8", peak_bytes=34 * MIB, cgroup="photowallhostcore.slice"),
    MemoryLine("host-core", 96 * MIB, "the slice's whole line",
               cgroup="photo-wall-host-core.service", parent="hostcore"),
    MemoryLine("base", 480 * MIB, "M 138 + S/E 90", peak_bytes=228 * MIB, cgroup="photowallbase.slice"),
    MemoryLine("broker", 96 * MIB, "E inside the measured slice (W4)",
               cgroup="photo-wall-app-broker.service", parent="base"),
    MemoryLine("display", 160 * MIB, "M 12 (the fireplace Pi, 2026-10-28) + the capture the shell "
               "allows (CAPTURE_BYTES, floor)", peak_bytes=12 * MIB, floor_bytes=CAPTURE_BYTES,
               cgroup="photo-wall-display.service", parent="base"),
    MemoryLine("display-controller", 64 * MIB, "E (W4)",
               cgroup="photo-wall-display-controller.service", parent="base"),
    MemoryLine("health", 64 * MIB, "E (W4); unchanged", cgroup="photo-wall-health.service", parent="base"),
    # Only while somebody looks (decision 0055). It takes the last room the base slice has.
    MemoryLine("page", 96 * MIB, "M 47: its resident peak with every library page counted as its own, on "
               "an x86-64 cloud machine (2026-12-31); not yet on a Pi", peak_bytes=47 * MIB,
               cgroup="photo-wall-page.service", parent="base"),
    # The log reader's own slice (decision 0051): what the Node logs can squeeze nothing but the reader.
    MemoryLine("logs", 48 * MIB, "E: a bus session (HostCore, the same shape, M 26) and journalctl",
               cgroup="photowalllogs.slice"),
    MemoryLine("log-reader", 48 * MIB, "the slice's whole line", cgroup="photo-wall-logs.service", parent="logs"),
    # Content's own slice (decision 0063): what Immich answers can squeeze nothing but Content. The kept
    # photos are files on /run, charged here too.
    MemoryLine("content", 224 * MIB, "M 92 (one real Pi, 2027-01-01), + 125: 50 photos of at most 2.5 MB, two Frames that each show a Show now",
               cgroup="photowallcontent.slice"),
    MemoryLine("content-program", 224 * MIB, "the slice's whole line", cgroup="photo-wall-content.service",
               parent="content"),
    # This Pi's media work (decision 0069): nothing between two photos, and one photo's memory while it is made.
    MemoryLine("media", 288 * MIB, "M 234 making a 3840 x 2880 picture of a 12-megapixel photo, every program of it "
               "together, on an x86-64 cloud machine (2027-01-01), + 25 the photo's copies, files; not yet on a Pi",
               cgroup="photowallmedia.slice"),
    MemoryLine("media-program", 288 * MIB, "the slice's whole line", cgroup="photo-wall-media.service", parent="media"),
    # The bus's own slice, outside the base slice (E-E3C-CUT-6), and persistent, so its counters
    # survive the bus's restarts (erratum E-E3C-S5-3); the unit is its one member.
    MemoryLine("bus", NODE_BUS_MEMORY_MAX,
               "contracts.node_link fit (E3b design §7.2); measured by checks.yml bus-fence",
               cgroup="photowallbus.slice"),
    MemoryLine("bus-server", NODE_BUS_MEMORY_MAX, "the slice's whole line",
               cgroup="photo-wall-bus.service", parent="bus"),
    MemoryLine("app", 992 * MIB, "M 229 anon (tar era) + the Player's file working set from its image "
               "(unmeasured, DR-9); texture budget 512; the media cache (MEDIA_CACHE_BYTES) fits beside "
               "both: M 599 that cannot be freed, videos playing for a day (the fireplace Pi, 2026-12-25)",
               peak_bytes=229 * MIB, floor_bytes=512 * MIB, cgroup="photowallapp.slice"),
    # The preparation slice's cap is its members' sum, never a literal (C2: images and the store
    # are charged to their writer).
    MemoryLine("preparation", sum(item.cap_bytes for item in _PREPARATION_MEMBERS),
               "C2: images and the store are charged to their writer; image lines, store residue and "
               "the process line", cgroup="photowallpreparation.slice"),
    *_PREPARATION_MEMBERS,
)
_LINES_BY_NAME: Final = {item.name: item for item in LINES}
# Every service line sits in a slice line of this table, never in PID1's default system.slice: a
# unit's own cgroup is recreated at each restart, so only a slice keeps a cumulative reading
# (memory.events, memory.peak) across one (erratum E-E3C-S5-3).
_SLICE_LINES: Final = {item.name for item in LINES if (item.cgroup or "").endswith(".slice")}
if len(_LINES_BY_NAME) != len(LINES) or any(
        item.cgroup is not None and item.name not in _SLICE_LINES and item.parent not in _SLICE_LINES
        for item in LINES):
    raise ValueError("memory_line_invalid")
# Every slice line's name: what HostCore reports the peak memory and out-of-memory kills of
# (appliance/host/host_linux.py), so a new slice is measured from its first release.
SLICE_NAMES: Final = tuple(item.name for item in LINES if item.name in _SLICE_LINES)


def line(name: str) -> MemoryLine:
    """The line called `name`; KeyError on an unknown name."""
    return _LINES_BY_NAME[name]


# Everything outside the program slices' members: the lines with no parent. What a board holds
# beyond them is the content line (design-r3 §2.4), which must exist on every class.
FIXED_BYTES: Final = sum(item.cap_bytes for item in LINES if item.parent is None)


def content_line(total_bytes: int) -> int:
    """The bytes a board of MemTotal `total_bytes` leaves for content beyond the fixed lines."""
    return total_bytes - FIXED_BYTES


# The store holds the image lines and its residue: bytes are counted once, as images.
IMAGE_ROOM_BYTES: Final = sum(line(name).cap_bytes for name in ("app-image", "app-image-rollback"))
STORE_BYTES: Final = IMAGE_ROOM_BYTES + line("store-residue").cap_bytes

CLASSES: tuple[DeviceClass, ...] = (
    DeviceClass("pi5-4gb", 3968 * MIB, STORE_BYTES),
    DeviceClass("pi5-8gb", 7168 * MIB, STORE_BYTES),
)
if not CLASSES or any(low.min_total_bytes >= high.min_total_bytes for low, high in zip(CLASSES, CLASSES[1:])):
    raise ValueError("device_class_invalid")


def check_content_line(lines: tuple[MemoryLine, ...], classes: tuple[DeviceClass, ...]) -> None:
    """Refuse a line table that leaves the smallest class no content line."""
    fixed = sum(item.cap_bytes for item in lines if item.parent is None)
    if min(item.min_total_bytes for item in classes) - fixed <= 0:
        raise ValueError("memory_line_no_content")


check_content_line(LINES, CLASSES)


def cgroup_path(name: str) -> str:
    """The line's cgroup directory under /sys/fs/cgroup: a slice line's slice (every program slice
    is top-level), a member's `<its slice>/<its unit>`; KeyError on an unknown or cgroup-less line."""
    item = line(name)
    if item.cgroup is None:
        raise KeyError(name)
    return item.cgroup if item.parent is None else f"{line(item.parent).cgroup}/{item.cgroup}"


class StorageShort(ValueError):
    """A refusal for memory or storage, always with its two numbers. The message is the fault
    (`node_storage_capacity` by default), so every current ValueError catcher is unchanged."""

    def __init__(self, required: int, room: int, fault: str = "node_storage_capacity"):
        super().__init__(fault)
        self.required, self.room, self.fault = required, room, fault


def memory_values(path: Path = MEMINFO) -> tuple[int, int]:
    values = {row.split(":", 1)[0]: int(row.split()[1]) * 1024 for row in path.read_text().splitlines() if row.startswith(("MemTotal:", "MemAvailable:"))}
    return values["MemTotal"], values["MemAvailable"]


def memory_total(path: Path = MEMINFO) -> int:
    try:
        rows = [row.split() for row in path.read_text().splitlines() if row.startswith("MemTotal:")]
        if len(rows) != 1 or len(rows[0]) != 3 or rows[0][2] != "kB" or not rows[0][1].isdigit():
            raise ValueError("meminfo_invalid")
        return int(rows[0][1]) * 1024
    except (OSError, UnicodeError) as error:
        raise ValueError("meminfo_invalid") from error


def memory_controller_present(path: Path = CONTROLLERS) -> bool:
    try:
        return "memory" in path.read_text().split()
    except (OSError, UnicodeError):
        return False


def device_class(total: int) -> DeviceClass:
    """The largest class this MemTotal admits; below the smallest, a refusal with its numbers."""
    admitted = [item for item in CLASSES if item.min_total_bytes <= total]
    if not admitted:
        raise StorageShort(CLASSES[0].min_total_bytes, total, "node_memory_class")
    return admitted[-1]


def cold_peak(references) -> int:
    """The store bytes a boot offer's roots hold: each distinct image once (no unpack, no copy)."""
    return sum({ref.environment_sha256: ref.size_bytes for ref in references if ref is not None}.values())


def admit_cold(references, *, total: int, available: int, free: int,
               resident: frozenset[str] = frozenset()) -> int:
    references = tuple(references)
    sizes = {ref.environment_sha256: ref.size_bytes for ref in references if ref is not None}
    missing = [size for digest, size in sizes.items() if digest not in resident]
    incremental = sum(missing)
    retained = sum(sizes.values())
    store = device_class(total).store_bytes
    if retained > store:
        raise StorageShort(retained, store)
    room = min(free, available - EMERGENCY_HEADROOM)
    if incremental > room:
        raise StorageShort(incremental, max(0, room))
    return incremental


def preparation_room(*, total: int, available: int, free: int, used: int) -> int:
    """The bytes a new preparation may stage: the smaller of the device class's store left, the
    free bytes, and MemAvailable above the emergency headroom; never below 0 (a refusal needs
    `required > room`, and required always exceeds 0, so the clamp changes no decision)."""
    # The class fixes the whole-store cap. MemAvailable already excludes resident images and
    # app pages; compare only the incremental image plus emergency headroom.
    return max(0, min(device_class(total).store_bytes - used, free, available - EMERGENCY_HEADROOM))


def admit_preparation(size_bytes: int, *, total: int, available: int, free: int,
                      used: int) -> int:
    incremental = size_bytes
    room = preparation_room(total=total, available=available, free=free, used=used)
    if incremental > room:
        raise StorageShort(incremental, room)
    return incremental
