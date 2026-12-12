"""No module of the Player reads this machine's wall clock, but to say a time to people.

The Player's time is Central's, carried forward on its own monotonic clock (player/show_clock.py).
A Pi's wall clock is wrong after a boot without a time source, and steps when one appears: read
anywhere in the package, it would bring back the 2026-11-08 black Frame. Mutation probe: restore
`self.clock.utc()` in player/service.py.

The one read allowed is player/service.py `wall_ms_to_show`, which words since when a Frame is not
drawn (decision 0038, step 5) and reaches `SinceClock` alone.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PLAYER = Path(__file__).resolve().parents[1] / "player"


ALLOWED = "wall_ms_to_show"


def _wall_clock_reads(source: str) -> list[int]:
    tree = ast.parse(source)
    shown = {node for function in ast.walk(tree)
             if isinstance(function, ast.FunctionDef) and function.name == ALLOWED for node in ast.walk(function)}
    bare_time = any(
        isinstance(node, ast.ImportFrom) and node.module == "time"
        and any(alias.name == "time" for alias in node.names)
        for node in ast.walk(tree)
    )
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or node in shown:
            continue
        called = node.func
        if isinstance(called, ast.Attribute) and (
                called.attr == "utc"
                or (called.attr in ("time", "time_ns") and isinstance(called.value, ast.Name)
                    and called.value.id == "time")):
            lines.append(node.lineno)
        elif bare_time and isinstance(called, ast.Name) and called.id == "time":
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize("source", [
    "self.clock.utc()", "time.time()", "time.time_ns()", "from time import time\ntime()",
])
def test_the_check_sees_each_way_of_reading_the_wall_clock(source):
    assert _wall_clock_reads(source)


@pytest.mark.parametrize("source", ["time.monotonic()", "self.clock.monotonic()", "time(1)"])
def test_the_check_leaves_the_monotonic_clock_alone(source):
    assert not _wall_clock_reads(source)


def test_no_player_module_reads_the_wall_clock():
    found = {
        path.name: reads
        for path in sorted(PLAYER.rglob("*.py"))
        if (reads := _wall_clock_reads(path.read_text()))
    }
    assert not found, f"the Player read the wall clock at {found}"


def test_the_one_read_allowed_goes_into_a_statements_time_and_nowhere_else():
    """Mutation probe: read `wall_ms()` in the service -> found outside `SinceClock(...)`."""
    tree = ast.parse((PLAYER / "service.py").read_text())
    worded = {id(node) for call in ast.walk(tree) if isinstance(call, ast.Call)
              and isinstance(call.func, ast.Name) and call.func.id == "SinceClock" for node in ast.walk(call)}
    read = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id in ("wall_ms", ALLOWED)]
    assert [node.id for node in read if id(node) not in worded] == [ALLOWED]      # the parameter's default
    assert [node.id for node in read if id(node) in worded] == ["wall_ms"]
