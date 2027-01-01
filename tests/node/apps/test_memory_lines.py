"""The memory line table (appliance/kernel/capacity.py LINES) against the node's systemd files and
the transient Player unit: every MemoryMax= is its line, members fit their slice, MemoryMin=
stays inside its line; the content line left on every class, and each shipped image within its
line. Config-file test: no systemd, no database."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest
from support.repo import REPO
from test_netboot_liveness import _parse_unit

from appliance.apps.process_linux import app_unit_properties
from appliance.kernel.capacity import (
    CAPTURE_PIXELS,
    CLASSES,
    GIB,
    LINES,
    MEDIA_CACHE_BYTES,
    MIB,
    STORE_BYTES,
    cgroup_path,
    check_content_line,
    content_line,
    line,
)
from scripts.node_release_writer import WriterError, check_line

SYSTEMD = REPO / "appliance/systemd"
# The unit files photo-wall-node installs (debian/photo-wall-node.install, its systemd globs).
NODE_UNITS: Final = tuple(sorted(
    path for line in (REPO / "debian/photo-wall-node.install").read_text().splitlines()
    if line.split()[1:] == ["usr/lib/systemd/system"]
    for path in REPO.glob(line.split()[0])))
UNITS: Final = frozenset(path.name for path in NODE_UNITS)
SIZES = {"K": 1024, "M": MIB, "G": GIB}


def _bytes(value: str) -> int:
    return int(value[:-1]) * SIZES[value[-1]] if value[-1] in SIZES else int(value)


def _memory(path: Path, key: str) -> list[int]:
    """Every `key=` value the file's [Service] or [Slice] section sets, in bytes."""
    sections = _parse_unit(path.read_text())
    return [_bytes(value) for section in ("Service", "Slice") for value in sections.get(section, {}).get(key, [])]


def test_every_node_unit_cap_is_its_line() -> None:
    by_cgroup = {item.cgroup: item for item in LINES if item.cgroup is not None}
    capped = {path.name: _memory(path, "MemoryMax") for path in NODE_UNITS if _memory(path, "MemoryMax")}
    assert capped, "no node unit sets MemoryMax="
    for name, values in capped.items():
        assert name in by_cgroup, f"{name} sets MemoryMax= but no line names it"
        assert values == [by_cgroup[name].cap_bytes], (name, values, by_cgroup[name])
    names = {path.name for path in NODE_UNITS}
    for cgroup, item in by_cgroup.items():
        assert cgroup in names, f"line {item.name} names {cgroup}, which is not a node unit file"
        assert capped.get(cgroup) == [item.cap_bytes], (item, capped.get(cgroup))


def test_every_line_unit_ships_and_sits_in_its_lines_slice() -> None:
    # The base ships every line's file (a slice PID1 made up from a Slice= alone would carry no cap),
    # and a member unit's Slice= is its parent line's slice, so cgroup_path is where PID1 puts it.
    for item in (entry for entry in LINES if entry.cgroup is not None):
        assert item.cgroup in UNITS, f"line {item.name}: photo-wall-node does not ship {item.cgroup}"
        if item.parent is not None:
            unit = _parse_unit((SYSTEMD / item.cgroup).read_text())
            assert unit["Service"]["Slice"] == [line(item.parent).cgroup], (item, unit["Service"].get("Slice"))
            assert cgroup_path(item.name) == f"{line(item.parent).cgroup}/{item.cgroup}"


def test_the_shell_refuses_captures_past_the_display_line() -> None:
    # Weston's line holds CAPTURE_BYTES, the capture of CAPTURE_PIXELS; the shell's capture gate
    # counts the same pixels (shell.c `capture_ask`; its refusals: tests/native_display_smoke.py
    # `capture_gate_cases`). Mutation probe: `#define CAPTURE_PIXELS 17694720` fails here.
    shell = (REPO / "appliance/display_host/native/shell.c").read_text()
    defined = re.findall(r"^#define CAPTURE_PIXELS (\d+)\b", shell, re.MULTILINE)
    assert defined == [str(CAPTURE_PIXELS)], defined
    assert line("display").floor_bytes == 3 * 4 * CAPTURE_PIXELS


def test_members_fit_inside_their_slice() -> None:
    members: dict[str, int] = defaultdict(int)
    for item in LINES:
        if item.parent is not None:
            members[item.parent] += item.cap_bytes
    assert members, "no line sits inside a slice"
    for parent, total in members.items():
        assert total <= line(parent).cap_bytes, (parent, total // MIB, line(parent).cap_bytes // MIB)


def test_every_memory_min_is_within_its_line() -> None:
    by_cgroup = {item.cgroup: item for item in LINES if item.cgroup is not None}
    protected = {path.name: _memory(path, "MemoryMin") for path in NODE_UNITS if _memory(path, "MemoryMin")}
    assert protected, "no node unit sets MemoryMin="
    for name, values in protected.items():
        assert name in by_cgroup, f"{name} sets MemoryMin= but no line names it"
        assert all(value <= by_cgroup[name].cap_bytes for value in values), (name, values, by_cgroup[name])


def test_the_transient_player_unit_cap_is_the_app_line() -> None:
    caps = [p for p in app_unit_properties(Path("/r"), ()) if p.startswith("MemoryMax=")]
    assert caps == [f"MemoryMax={line('app').cap_bytes}"], caps


def test_the_media_cache_fits_the_players_tmp_and_the_app_line() -> None:
    # The cache is files on the Player's /tmp, whose pages the app line pays for beside the
    # Player's own memory and its texture budget (the line's peak and floor).
    mounts = next(p for p in app_unit_properties(Path("/r"), ()) if p.startswith("TemporaryFileSystem="))
    tmp = re.search(r" /tmp:\S*size=(\w+)", mounts)
    assert tmp is not None and _bytes(tmp[1]) > MEDIA_CACHE_BYTES, mounts
    app = line("app")
    assert app.peak_bytes is not None
    assert app.peak_bytes + app.floor_bytes + MEDIA_CACHE_BYTES <= app.cap_bytes


def test_the_content_line_is_what_a_board_holds_beyond_the_fixed_lines() -> None:
    # Design-r3 §2.4 after E2c (brief §3(b)), less the manager image (S4c-2b-ii), the log reader's 48
    # (decision 0051), Content's 224 (decision 0063) and this Pi's media work's 256 (decision 0068): fixed
    # 3928 MiB; the measured 4 GB board and the class floor.
    assert content_line(4045 * MIB) == 117 * MIB
    assert content_line(3936 * MIB) == 8 * MIB
    assert line("preparation").cap_bytes == 864 * MIB
    assert STORE_BYTES == 672 * MIB


def test_a_line_table_that_leaves_no_content_line_is_refused() -> None:
    check_content_line(LINES, CLASSES)
    floor = min(item.min_total_bytes for item in CLASSES)
    # Raise the app line until the smallest class has no content left, then one byte short of it.
    exhausted = tuple(replace(item, cap_bytes=item.cap_bytes + content_line(floor), peak_bytes=None)
                      if item.name == "app" else item for item in LINES)
    with pytest.raises(ValueError, match="^memory_line_no_content$"):
        check_content_line(exhausted, CLASSES)
    one_left = tuple(replace(item, cap_bytes=item.cap_bytes - 1) if item.name == "app" else item
                     for item in exhausted)
    check_content_line(one_left, CLASSES)


def test_a_shipped_image_over_its_line_fails_the_component_build() -> None:
    """The release writer (scripts/node_release_writer.py) ships no image over its line."""
    check_line("app", line("app-image").cap_bytes)
    with pytest.raises(WriterError, match="^node_components_image_over_line$"):
        check_line("app", 321 * MIB)
