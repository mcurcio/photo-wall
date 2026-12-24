"""The Player unit's device grants: the GPU render node and the HEVC decoder, never raw KMS.

The sysfs tree is the Pi 5's as read on the test Pi (75628d0c, kernel 6.18, 2026-10-09):
v3d owns card0 and renderD128, vc4-drm owns card1 (the display controller), and the HEVC
decoder registers a video node and its media-controller node on one platform device. The media
node's layout is the same Pi's as read on 2026-12-24: the kernel has no `media` class, only the
`media` bus, and the entry sits directly under its platform device with no `device` link. The tree
here once gave media nodes the class layout, so every video was refused on the Pi while this passed.
"""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from appliance.apps import device_grants
from appliance.apps import process_linux as linux
from appliance.apps.device_grants import DeviceGrant, player_device_grants
from appliance.apps.process_linux import PW_DISPLAY_GID, app_unit_properties
from appliance.kernel.display_paths import WAYLAND_DIRECTORY, WAYLAND_SOCKET

RENDER_GID, VIDEO_GID = 991, 44  # the Pi's base; tests resolve them through the group lookup
GROUPS = {"render": RENDER_GID, "video": VIDEO_GID}
REPO = Path(__file__).resolve().parents[3]


def node(sysfs: Path, klass: str, name: str, device: str, driver: str, *, title: str | None = None,
         devname: str | None = None) -> None:
    platform = sysfs / "devices/platform/axi" / device
    (platform / "driver").parent.mkdir(parents=True, exist_ok=True)
    drivers = sysfs / "bus/platform/drivers" / driver
    drivers.mkdir(parents=True, exist_ok=True)
    if not (platform / "driver").is_symlink():
        (platform / "driver").symlink_to(drivers)
    entry = platform / klass / name
    entry.mkdir(parents=True)
    (entry / "device").symlink_to(platform)
    (entry / "uevent").write_text(f"MAJOR=1\nMINOR=2\nDEVNAME={devname or name}\n")
    if title is not None:
        (entry / "name").write_text(title + "\n")
    (sysfs / "class" / klass).mkdir(parents=True, exist_ok=True)
    (sysfs / "class" / klass / name).symlink_to(entry)


def media_node(sysfs: Path, name: str, device: str) -> None:
    """A media controller as the kernel registers it: on the `media` bus, under its platform device
    (made by `node`), with no class entry and no `device` link."""
    entry = sysfs / "devices/platform/axi" / device / name
    entry.mkdir()
    (entry / "uevent").write_text(f"MAJOR=1\nMINOR=2\nDEVNAME={name}\n")
    bus = sysfs / "bus/media/devices"
    bus.mkdir(parents=True, exist_ok=True)
    (bus / name).symlink_to(entry)


@pytest.fixture
def pi5(tmp_path):
    sysfs = tmp_path / "sys"
    node(sysfs, "drm", "card0", "1002000000.v3d", "v3d", devname="dri/card0")
    node(sysfs, "drm", "renderD128", "1002000000.v3d", "v3d", devname="dri/renderD128")
    node(sysfs, "drm", "card1", "axi:gpu", "vc4-drm", devname="dri/card1")
    node(sysfs, "video4linux", "video19", "1000800000.codec", "rpi-hevc-dec", title="rpi-hevc-dec")
    media_node(sysfs, "media1", "1000800000.codec")
    node(sysfs, "video4linux", "video0", "1f00128000.csi", "rp1-cfe", title="rp1-cfe-csi2_ch0")
    media_node(sysfs, "media0", "1f00128000.csi")
    return sysfs


def test_the_pi5_grants_are_the_v3d_render_node_and_the_hevc_decoder(pi5):
    assert player_device_grants(pi5, group_id=GROUPS.get) == (
        DeviceGrant("/dev/dri/renderD128", RENDER_GID),
        DeviceGrant("/dev/video19", VIDEO_GID),
        DeviceGrant("/dev/media1", VIDEO_GID))


def test_a_render_node_of_another_driver_and_a_missing_group_are_not_granted(tmp_path):
    sysfs = tmp_path / "sys"
    node(sysfs, "drm", "renderD128", "gpu", "vc4-drm", devname="dri/renderD128")
    node(sysfs, "drm", "renderD129", "1002000000.v3d", "v3d", devname="dri/renderD129")
    assert player_device_grants(sysfs, group_id=GROUPS.get) == (
        DeviceGrant("/dev/dri/renderD129", RENDER_GID),)
    assert player_device_grants(sysfs, group_id={}.get) == ()
    assert player_device_grants(sysfs, group_id={"render": 0}.get) == ()  # never root's group
    assert player_device_grants(tmp_path / "empty", group_id=GROUPS.get) == ()


@pytest.mark.parametrize("path", ["/dev/dri/card0", "/dev/dri/card1", "/dev/dma_heap/system",
                                  "/dev/dri/renderD128/../card1", "/run/dri/renderD128"])
def test_raw_kms_and_anything_else_can_never_be_a_grant(path):
    with pytest.raises(ValueError, match="device_grant"):
        DeviceGrant(path, RENDER_GID)
    with pytest.raises(ValueError, match="device_grant"):
        DeviceGrant("/dev/dri/renderD128", 0)


def test_the_unit_keeps_private_devices_and_grants_exactly_the_nodes(pi5):
    props = app_unit_properties(Path("/r"), player_device_grants(pi5, group_id=GROUPS.get))
    assert "PrivateDevices=yes" in props
    assert [p for p in props if p.startswith("DeviceAllow=")] == [
        "DeviceAllow=/dev/dri/renderD128 rw", "DeviceAllow=/dev/video19 rw", "DeviceAllow=/dev/media1 rw"]
    assert "BindReadOnlyPaths=/dev/dri/renderD128 /dev/video19 /dev/media1" in props
    assert f"SupplementaryGroups={VIDEO_GID} {RENDER_GID} 10005" in props
    assert not any("card" in p or "dma_heap" in p or "char-drm" in p for p in props)
    assert not any(p.startswith(("BindPaths=", "DevicePolicy=")) for p in props)


def test_without_a_gpu_the_unit_has_no_device_grant():
    props = app_unit_properties(Path("/r"), ())
    assert "PrivateDevices=yes" in props and "SupplementaryGroups=10005" in props
    assert not any(p.startswith("DeviceAllow=") or "/dev/" in p for p in props)


def test_start_spawns_the_player_with_this_nodes_grants(pi5, tmp_path, monkeypatch):
    driver = linux.SystemdAppProcessDriver(tmp_path / "roots", None, base_abi="b", graphics_abi="g",
                                           plugin_abi="p", sysfs=pi5)
    environment = SimpleNamespace(environment_sha256="e" * 64, entry_point="/usr/bin/photo-wall-player")
    store = {"selected": {"environment": "env"}}
    driver.store = SimpleNamespace(read=store.get, write=store.__setitem__)
    monkeypatch.setattr(linux, "primitive", lambda value: "env")
    monkeypatch.setattr(driver, "current", lambda: None)
    monkeypatch.setattr(driver, "verify", lambda environment: True)
    monkeypatch.setattr(driver, "_await_unit_unloaded", lambda previous: None)
    monkeypatch.setattr(driver, "_observe", lambda *args: "running")
    monkeypatch.setattr(driver, "display_incarnation", lambda: "weston-1")
    monkeypatch.setattr(device_grants.grp, "getgrnam",
                        lambda name: SimpleNamespace(gr_gid=GROUPS[name]))  # the base's group database
    commands = []
    monkeypatch.setattr(linux.subprocess, "run", lambda command, **kwargs: commands.append(command))
    assert driver.start(environment, uuid4()) == "running"
    [command] = commands
    properties = [command[i + 1] for i, word in enumerate(command) if word == "--property"]
    assert "DeviceAllow=/dev/dri/renderD128 rw" in properties
    assert f"SupplementaryGroups={VIDEO_GID} {RENDER_GID} 10005" in properties
    assert not any("card" in p for p in properties)
    assert store["launch"]["display"] == "weston-1"  # the incarnation this Player is bound to


def test_no_job_on_the_display_unit_ever_starts_the_player():
    """One owner of the Player's lifecycle, the broker (incident 2026-10-13, v0.35.0): a signal range
    change restarted Weston, systemd turned the restart into a try-restart of the Player bound to
    it (`BindsTo=`), the Player came back as a run the broker never launched, and the broker
    crashed on it. systemd's transaction code propagates a restart as a try-restart along every
    dependency with the PROPAGATE_STOP atom (BindsTo=, Requires=, Requisite=, PartOf=); Wants=
    starts the display along with the Player. Only StopPropagatedFrom= (stop, never restart) and
    After= (ordering) may name the display unit. Mutation probe: restore BindsTo= -> fails."""
    from appliance.kernel.display_paths import DISPLAY_UNIT

    props = app_unit_properties(Path("/r"), ())
    naming = sorted(p.split("=", 1)[0] for p in props if DISPLAY_UNIT in p.split("=", 1)[1].split())
    assert naming == ["After", "StopPropagatedFrom"]
    assert f"StopPropagatedFrom={DISPLAY_UNIT}" in props and f"After={DISPLAY_UNIT}" in props
    assert "Restart=no" in props


def test_the_player_reaches_weston_through_the_socket_directory_bound_to_one_incarnation():
    props = app_unit_properties(Path("/r"), ())
    binds = next(p for p in props if p.startswith("BindReadOnlyPaths=/run/photo-wall-app-proof")).split("=", 1)[1]
    assert str(WAYLAND_DIRECTORY) in binds.split()  # the directory, at the same path
    assert not any("wayland-0" in bind for bind in binds.split())  # never the socket file
    environment = next(p for p in props if p.startswith("Environment=")).split("=", 1)[1].split()
    assert f"WAYLAND_DISPLAY={WAYLAND_SOCKET}" in environment
    assert "XDG_RUNTIME_DIR=/run/photo-wall-wayland" in environment  # the Player's own tmpfs
    assert any(p.startswith("SupplementaryGroups=") and str(PW_DISPLAY_GID) in p.split("=")[1].split()
               for p in props)  # pw-display: traverses the 0750 directory


def test_pw_display_is_the_bases_fixed_gid():
    source = (REPO / "debian/photo-wall-node.sysusers").read_text()
    assert f'u pw-display {PW_DISPLAY_GID} "Photo Wall display" /nonexistent' in source.splitlines()


@pytest.mark.parametrize("shown,expected", [
    ("ActiveState=active\nInvocationID=0f6e0c7d9c4a4e0e8d1f2a3b4c5d6e7f\nJob=\n", "0f6e0c7d-9c4a-4e0e-8d1f-2a3b4c5d6e7f"),
    ("ActiveState=activating\nInvocationID=0f6e0c7d9c4a4e0e8d1f2a3b4c5d6e7f\nJob=812\n", None),
    # A restart queued (a signal range change): the Weston on its way out is not up.
    ("ActiveState=active\nInvocationID=0f6e0c7d9c4a4e0e8d1f2a3b4c5d6e7f\nJob=813\n", None),
    ("ActiveState=inactive\nInvocationID=\nJob=\n", None)])
def test_the_display_incarnation_is_the_active_westons_invocation(tmp_path, monkeypatch, shown, expected):
    driver = linux.SystemdAppProcessDriver(tmp_path, None, base_abi="b", graphics_abi="g", plugin_abi="p")
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout=shown)
    monkeypatch.setattr(linux.subprocess, "run", run)
    assert driver.display_incarnation() == expected
    assert calls == [["/usr/bin/systemctl", "show", "photo-wall-display.service",
                      "--property=ActiveState,InvocationID,Job"]]


@pytest.mark.parametrize("load,quiet,expected", [("not-found", True, True), ("loaded", True, False),
                                                 ("not-found", False, False)])
def test_the_unit_is_collected_only_unloaded_and_quiet(tmp_path, monkeypatch, load, quiet, expected):
    driver = linux.SystemdAppProcessDriver(tmp_path, None, base_abi="b", graphics_abi="g", plugin_abi="p")
    monkeypatch.setattr(linux, "systemctl_show", lambda unit: {"LoadState": load})
    monkeypatch.setattr(driver, "absent_and_quiescent", lambda: quiet)
    assert driver.unit_collected() is expected
