"""What the console says of a Node's own health outside its page (decision 0038, step 7), run under Node:
domain/hosts-read.ts `servedNode`, domain/node-readings.ts (the numbers a Node last stated, unjudged)
and domain/node-health.ts (Home's cards, worded by domain/home-reports.ts `piFaultView`, and the Frame
page's one line). Every word and every severity is Central's as it serves them; the console judges no
temperature and no silence. And useSnapshot.js `readHealth`. Without Node it skips on a developer
machine, but FAILS where the checks are meant to run in full. The browser half, over Central's real read,
is tests/browser/test_host_health_browser.py.

Mutation probes: work a severity out of the word instead of reading `needs_you` -> the severity case
fails; list a trouble for a Node Central cannot tell of -> the reach case fails.
"""
import json
import subprocess
from pathlib import Path

import pytest
from test_console_flow import _require_node
from test_console_routes_r4 import ESBUILD, _require_esbuild

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = r"""
const { read, readings, health, reports } = await import(process.argv[1]);
const asks = JSON.parse(process.argv[2]);
const modules = { ...read, ...readings, ...health, ...reports };
console.log(JSON.stringify(asks.map(([name, ...given]) => modules[name](...given) ?? null)));
"""


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    _require_node()
    _require_esbuild()
    folder = tmp_path_factory.mktemp("node-health")
    entry = folder / "entry.js"
    entry.write_text("".join(f'export * as {name} from "{SRC / "domain" / module}";\n' for name, module in (
        ("read", "hosts-read.ts"), ("readings", "node-readings.ts"), ("health", "node-health.ts"), ("reports", "home-reports.ts"))))
    bundle = folder / "entry.mjs"
    subprocess.run([str(ESBUILD), str(entry), "--bundle", "--format=esm", "--platform=node", f"--outfile={bundle}",
                    "--log-level=error"], check=True, timeout=60)

    def run(*asks):
        result = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, "--", bundle.as_uri(), json.dumps(asks)],
                                capture_output=True, text=True, timeout=30, check=False)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    return run


def need(word, severity):
    return {"layer": "node", "word": word, "severity": severity}


def served(*needs, host=None, facts=None, **stated):
    node = {"reach": "online", "version": "v1", "boot": "b", "kind": None, "start": {"step": "done", "failed": None},
            "wrong": [], "since": 700, "last_heard": None, **stated}
    return {"device_id": "device-a", "name": "Node 3f2a9c", "layers": {"node": node, "player": None, "ports": []},
            "needs_you": list(needs), "host": host, "facts": facts}


SILENT = {"version": None, "boot": None, "start": None, "wrong": "cant_tell"}


def test_a_node_is_found_in_the_read_by_its_device_or_is_not_there(ask):
    node = served()
    assert ask(("servedNode", {"devices": [node]}, "device-a"), ("servedNode", {"devices": [node]}, "device-b"),
               ("servedNode", None, "device-a")) == [node, None, None]


def test_a_nodes_readings_are_what_it_stated_with_no_verdict(ask):
    """Its page's Details: the Node says itself how it is, so no band and no silence reach a reading,
    however hot or old."""
    metric = lambda name, value, unit: {"name": name, "value": value, "unit": unit, "source": "host_sampler"}  # noqa: E731
    host = {"received_at": 880, "fault_code": None, "metrics": [
        metric("soc_temperature", 95, "celsius"), metric("cpu_busy", 23, "percent"),
        metric("runtime_available", 1.2e9, "bytes"), metric("made_up", 3, "count")]}
    facts = {"first_received_at": 700, "kernel_release": "6.6.51+rpt-rpi-v8", "interface": "eth0", "link_state": "up",
             "address": "192.168.1.40", "base_tag": "2026.10.01", "reset_cause": "watchdog"}
    twice = {**host, "metrics": [*host["metrics"], metric("cpu_busy", 50, "percent"), metric("link_speed", 1000, "megabits_per_second")]}
    full, no_facts, doubled, unstated, nothing = ask(
        ("readings", served(host=host, facts=facts)), ("readings", served(host=host)), ("readings", served(host=twice)),
        ("readings", served()), ("readings", None))
    assert full["statedAt"] == 880
    assert [(value["label"], value["text"]) for value in full["values"]] == [
        ("Temperature", "95 °C"), ("CPU", "23 % busy"), ("Storage", "1.2 GB free in /run"), ("Network address", "192.168.1.40"),
        ("Network", "eth0 up"), ("Kernel", "6.6.51+rpt-rpi-v8"), ("Base system", "2026.10.01"),
        ("Last start", "after a hardware watchdog reset")]
    # A number this console has no words for is listed as it is.
    assert full["every"][-1] == "made up: 3 count"
    assert [value["text"] for value in no_facts["values"]] == ["95 °C", "23 % busy", "1.2 GB free in /run"]
    # Stated twice: nobody can tell which holds.
    assert [value["text"] for value in doubled["values"]] == ["95 °C", "1.2 GB free in /run", "1000 Mb/s"]
    assert unstated == nothing == {"statedAt": None, "values": [], "every": []}


def cards(ask, node, names=("Kitchen",)):
    [troubles] = ask(("nodeTroubles", node))
    views = ask(*(("piFaultView", trouble, "Pi 3f2a9c", names) for trouble in troubles)) if troubles else []
    return [(view["verdict"]["severity"], view["verdict"]["label"], view["what"], view["details"]) for view in views]


def test_home_says_what_central_states_of_a_node_and_nothing_of_one_that_is_well(ask):
    assert cards(ask, served()) == []
    assert cards(ask, served(need("too_hot", "alarm"), wrong=["too_hot"])) == [
        ("alarm", "Pi fault", "It reports: too hot. It feeds Kitchen.", "Node 3f2a9c: Too hot")]
    assert cards(ask, served(need("low_power", "notice"), need("part_stopped", "alarm"), wrong=["low_power", "part_stopped"])) == [
        ("notice", "Pi fault", "It reports: low power. It feeds Kitchen.", "Node 3f2a9c: Low power"),
        ("alarm", "Pi fault", "It reports: part of its software stopped. It feeds Kitchen.", "Node 3f2a9c: Part of its software stopped")]
    assert cards(ask, served(need("offline", "alarm"), **SILENT, reach="offline", last_heard=600)) == [
        ("alarm", "Pi fault", "It has stopped reporting its own health. It feeds Kitchen.", "Node 3f2a9c: Offline")]
    # Online and silent on its health: a release from before it spoke, or the part that says so has stopped.
    assert [card[:3] for card in cards(ask, served(**SILENT), names=())] == [
        ("unknown", "No Pi report", "It has not reported its own health yet.")]
    assert [card[:3] for card in cards(ask, served(wrong="cant_tell"), names=())] == [
        ("unknown", "No Pi report", "It has stopped reporting its own health.")]


def test_a_node_central_cannot_tell_of_or_that_nobody_misses_raises_nothing(ask):
    """Central's own trouble is Home's house problem; Offline while it reboots is not a person's."""
    assert cards(ask, served(**SILENT, reach="cant_tell")) == []
    assert cards(ask, served(**SILENT, reach="offline")) == []


def test_the_severity_is_centrals_never_the_words(ask):
    assert [card[0] for card in cards(ask, served(need("too_hot", "notice"), wrong=["too_hot"]))] == ["notice"]
    assert [card[0] for card in cards(ask, served(need("storage_low", "alarm"), wrong=["storage_low"]))] == ["alarm"]


def test_the_frame_pages_line_is_the_worst_word_else_healthy(ask):
    both = served(need("low_power", "notice"), need("too_hot", "alarm"), wrong=["low_power", "too_hot"])
    assert ask(*(("nodeChip", node) for node in (
        served(), both, served(need("offline", "alarm"), **SILENT, reach="offline"), served(**SILENT), served(wrong="cant_tell"),
        # Never "Healthy" for one Central does not reach.
        served(**SILENT, reach="offline"), served(**SILENT, reach="cant_tell")))) == [
            {"text": "Healthy", "severity": "ok"}, {"text": "Too hot", "severity": "alarm"}, {"text": "Offline", "severity": "alarm"},
            {"text": "Can't tell", "severity": "unknown"}, {"text": "Can't tell", "severity": "unknown"},
            {"text": "Offline", "severity": "unknown"}, {"text": "Can't tell", "severity": "unknown"}]


HEALTH_SCRIPT = r"""
const { readHealth } = await import(process.argv[1]);
console.log(JSON.stringify([
  readHealth(true, { status: "ok", scheduler: { status: "ok", steps: {} } }),
  readHealth(true, { status: "degraded", scheduler: { status: "ok",
    steps: { planning: { status: "failing", since: 900, reason: "boom" }, status: { status: "ok" } } } }),
  readHealth(false, { status: "unavailable", database: true, scheduler: { status: "stale", steps: {} } }),
  readHealth(false, { status: "unavailable", database: false }),
  readHealth(true, null),
  readHealth(false, null),
]));
"""


def test_read_health_is_the_status_and_its_reason_only():
    """A failing step and a stalled scheduler are named in `reason` alone. Mutation probe: return
    `scheduler` again from `readHealth` -> the shapes differ."""
    _require_node()
    result = subprocess.run(["node", "--input-type=module", "-e", HEALTH_SCRIPT, (SRC / "useSnapshot.js").as_uri()],
                            capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        {"status": "ok", "reason": None},
        {"status": "degraded", "reason": "planning failing"},
        {"status": "unavailable", "reason": "scheduler stale"},
        {"status": "unavailable", "reason": "database unavailable"},
        {"status": "ok", "reason": None},
        {"status": "unavailable", "reason": None},
    ]
