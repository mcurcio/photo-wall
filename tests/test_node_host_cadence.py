"""Host Management's cadence (console DDD §63, bead T1): the sampler's
`soc_temperature` (omitted when unreadable, never zero), and its facts read on its own
monotonic clock. No database."""
from node.host.fake_host import host_runner

from appliance.host.host_linux import LinuxHostSampler
from contracts.node_state import HOST_METRICS_EVERY


def _proc(tmp_path):
    """A fake /proc; the caller's monkeypatch fixes the boot clock (CLOCK_BOOTTIME is Linux-only)."""
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 500 kB\n")
    (proc / "loadavg").write_text("0.50 0.40 0.30 1/100 1234\n")
    return proc


def _rows(sampler):
    return {row[0]: row for row in sampler.sample()}


def test_a_thermal_zone_reading_yields_soc_temperature_in_celsius(tmp_path, monkeypatch):
    monkeypatch.setattr("appliance.host.host_linux.boottime_ms", lambda: 5000)
    sys_root = tmp_path / "sys"
    zone = sys_root / "class/thermal/thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "temp").write_text("81234\n")
    sampled = LinuxHostSampler(_proc(tmp_path), tmp_path, sys_root).sample()
    assert [row for row in sampled if row[0] == "soc_temperature"] == [("soc_temperature", 81.2, "celsius")]


def test_no_readable_thermal_zone_sends_no_temperature_row(tmp_path, monkeypatch):
    monkeypatch.setattr("appliance.host.host_linux.boottime_ms", lambda: 5000)
    proc = _proc(tmp_path)
    assert "soc_temperature" not in _rows(LinuxHostSampler(proc, tmp_path, tmp_path / "no-sys"))
    zone = tmp_path / "sys/class/thermal/thermal_zone0"
    zone.mkdir(parents=True)
    (zone / "temp").write_text("not a number\n")
    assert "soc_temperature" not in _rows(LinuxHostSampler(proc, tmp_path, tmp_path / "sys"))


def test_the_runner_samples_every_tick_and_reads_its_facts_once_per_interval():
    """Every 2 s tick samples the metrics for the host line; the facts are read once per
    HOST_METRICS_EVERY on the runner's own monotonic clock (decision 0034: nothing is posted)."""
    clock, sampled, read = [100.0], [], []
    runner = host_runner({}, monotonic=lambda: clock[0])
    runner.sampler.sample = lambda: sampled.append(clock[0]) or (("uptime", 1, "seconds"),)
    runner.sampler.facts = lambda: read.append(clock[0]) or {}
    while clock[0] < 160:
        runner.tick()
        clock[0] += 2
    assert len(sampled) == 30
    assert read[0] == 100.0 and len(read) == 60 // HOST_METRICS_EVERY
    assert all(later - earlier >= HOST_METRICS_EVERY for earlier, later in zip(read, read[1:]))
