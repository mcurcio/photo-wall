"""Base-owned exact-root systemd effect driver. No shell or host app interpreter."""
from __future__ import annotations

import logging
import os
import stat
import subprocess
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path, PurePosixPath
from uuid import UUID

from appliance.apps.broker import (
    AppUnitSettling,
    ForeignAppUnit,
    Launch,
    PurposefulRestart,
    RunningApp,
)
from appliance.apps.device_grants import DeviceGrant, player_device_grants
from appliance.apps.environment import mounted_root
from appliance.apps.lifecycle_storage import primitive, running_from
from appliance.apps.stop_linux import STOP_TIMEOUT_SECONDS
from appliance.kernel.app_facts import PLAYER_UID, PLAYER_UNIT
from appliance.kernel.boot_store import BootStore
from appliance.kernel.capacity import PLAYER_TMP_BYTES, ROOT_IMAGES, line
from appliance.kernel.clock import boottime_ms
from appliance.kernel.display_paths import (
    DISPLAY_UNIT,
    PURPOSEFUL_RESTART,
    WAYLAND_DIRECTORY,
    WAYLAND_SOCKET,
)
from appliance.kernel.image_mount import ImageMounter, SystemdImageMounter
from appliance.process_identity import read_proc_start_ticks
from contracts.app_environment import AppEnvironmentRefV2
from contracts.node_app_link import PLAYER_PROBE_SOCKET, PROBE_SOCKET
from contracts.node_boot import APP_PACKAGE
from contracts.node_protocol import NodeProcessIdentity

LOG = logging.getLogger(__name__)
UNIT = PLAYER_UNIT
# pw-display's fixed id (the base's sysusers.d, debian/photo-wall-node.sysusers): the Player joins
# it to traverse WAYLAND_DIRECTORY (0750) and connect to the socket.
PW_DISPLAY_GID = 10005
APP_PROPERTIES = ("LoadState", "ActiveState", "SubState", "MainPID", "InvocationID", "ControlGroup",
                  "RootDirectory")
DISPLAY_PROPERTIES = ("ActiveState", "InvocationID", "Job")
# What `systemctl show` answers for a unit PID1 does not hold; every other property is empty.
NOT_LOADED = {"LoadState": "not-found", "ActiveState": "inactive", "SubState": "dead", "MainPID": "0"}
# A unit between states: nothing is known about its process this turn (AppUnitSettling).
SETTLING_STATES = frozenset({"activating", "deactivating", "reloading"})


def _ask_stop() -> None:
    """`systemctl --no-block stop` of the app's unit: the one stop the broker asks of PID1 (a unit
    that is not its launch's, or a person's restart); CalledProcessError when PID1 refuses it."""
    subprocess.run(["/usr/bin/systemctl", "--no-block", "stop", UNIT], check=True, timeout=5,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env={"PATH": "/usr/bin", "LANG": "C"})


def systemctl_show(unit: str, properties: tuple[str, ...] = APP_PROPERTIES) -> dict[str, str]:
    result = subprocess.run(["/usr/bin/systemctl", "show", unit, "--property=" + ",".join(properties)],
                            capture_output=True, text=True, timeout=5, check=True,
                            env={"PATH": "/usr/bin", "LANG": "C"})
    if len(result.stdout) > 16384:
        raise ValueError("process_observation_bound")
    rows = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if set(rows) != set(properties):
        raise ValueError("process_observation_invalid")
    if rows["InvocationID"]:
        rows["InvocationID"] = str(UUID(rows["InvocationID"]))
    elif rows.get("MainPID", "0") != "0":
        raise ValueError("process_invocation_missing")
    return rows


def unit_loaded(unit: str) -> bool:
    """Whether PID1 holds `unit` now, in any state. `systemctl list-units` reads only the units PID1
    holds, where `systemctl show` of a name it does not hold asks it to load that name, and a
    collected transient unit's load logs "Failed to open /run/systemd/transient/..." each time
    (issue #136)."""
    result = subprocess.run(["/usr/bin/systemctl", "list-units", "--all", "--plain", "--no-legend",
                             "--full", "--", unit],
                            capture_output=True, text=True, timeout=5, check=True,
                            env={"PATH": "/usr/bin", "LANG": "C"})
    if len(result.stdout) > 16384:
        raise ValueError("process_observation_bound")
    return any(unit in line.split() for line in result.stdout.splitlines())


def process_root_matches(proc: Path, pid: int, root: Path) -> bool:
    """Compare kernel filesystem identity across pivot_root mount namespaces.

    /proc/PID/root's textual target can be '/' even for an isolated root. stat
    follows that process's root capability and identifies the actual directory.
    """
    descriptor = -1
    try:
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        expected = os.fstat(descriptor)
        actual = (proc / str(pid) / "root").stat()
        current = root.lstat()
        identity = expected.st_dev, expected.st_ino
        return (expected.st_nlink > 0 and actual.st_nlink > 0
                and (actual.st_dev, actual.st_ino) == identity
                and (current.st_dev, current.st_ino) == identity)
    except OSError:
        return False
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def app_unit_properties(root: Path, devices: Sequence[DeviceGrant]) -> tuple[str, ...]:
    """Single production sandbox definition, also exercised by real PID1 probes.

    The broker is the one owner of the Player's lifecycle: no job on another unit ever starts it.
    It stops with its Weston incarnation (`StopPropagatedFrom=` the display unit: a stop or restart
    of Weston, or Weston dying, stops the Player and never starts it) and a start waits for a
    pending Weston start's READY=1 (`After=`). `BindsTo=`, `Requires=`, `Requisite=` and `PartOf=`
    are never used: systemd turns a restart of the display unit into a try-restart along each of
    them, which started a Player the broker never launched (incident 2026-10-13, a signal range
    change). `Restart=no`: the broker alone starts the Player, once at cold start, again only for
    a Weston Display restarted on purpose, and for a release a person applies; any other exit
    stays down until a person reboots (`appliance.apps.broker.start_for_display`, issue #125).
    `PYTHONFAULTHANDLER=1` puts
    the Python stack of a crash in its journal. It reaches Weston through
    WAYLAND_DIRECTORY, bound in whole at the same path (the directory outlives every Weston, so
    the bind never holds a stale socket), with WAYLAND_DISPLAY the socket's absolute path; its
    XDG_RUNTIME_DIR stays its own private tmpfs.

    Deny-by-default devices (`PrivateDevices=yes`): the only device nodes in the Player's `/dev`
    are `devices` (`player_device_grants`), each bound in read-only (a read-only mount never
    stops a device node opening read-write), allowed by the cgroup device policy and opened
    through its group. Raw DRM/KMS (`card*`) can never be among them (`DeviceGrant`).
    """
    groups = " ".join(str(gid) for gid in sorted({PW_DISPLAY_GID, *(d.gid for d in devices)}))
    grants = tuple(f"DeviceAllow={device.path} rw" for device in devices)
    if devices:
        grants += ("BindReadOnlyPaths=" + " ".join(device.path for device in devices),)
    return (
        f"StopPropagatedFrom={DISPLAY_UNIT}", f"After={DISPLAY_UNIT}",
        f"RootDirectory={root}", f"User={PLAYER_UID}", f"Group={PLAYER_UID}", f"SupplementaryGroups={groups}", "Slice=photowallapp.slice",
        "ProtectSystem=strict", "ProtectHome=yes", "PrivateDevices=yes", "PrivateTmp=yes",
        "NoNewPrivileges=yes", "CapabilityBoundingSet=", "RestrictSUIDSGID=yes",
        "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectControlGroups=yes",
        "RestrictNamespaces=yes", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6",
        f"MemoryMax={line('app').cap_bytes}", "MemorySwapMax=0", "OOMScoreAdjust=500", "TasksMax=128", "CPUQuota=200%",
        f"TemporaryFileSystem=/run:rw,nosuid,nodev,size=64M /run/photo-wall-wayland:rw,nosuid,nodev,noexec,size=1M,uid={PLAYER_UID},gid={PLAYER_UID},mode=0700 /tmp:rw,nosuid,nodev,size={PLAYER_TMP_BYTES}",
        f"BindReadOnlyPaths={PurePosixPath(PROBE_SOCKET).parent}:{PurePosixPath(PLAYER_PROBE_SOCKET).parent} {WAYLAND_DIRECTORY} /etc/photo-wall/public.json:/etc/photo-wall/public.json /etc/resolv.conf:/etc/resolv.conf",
        *grants,
        "RuntimeMaxSec=infinity", "Restart=no", "KillMode=control-group",
        f"TimeoutStopSec={STOP_TIMEOUT_SECONDS}", "Delegate=no",
        f"Environment=HOME=/tmp XDG_RUNTIME_DIR=/run/photo-wall-wayland WAYLAND_DISPLAY={WAYLAND_SOCKET} GDK_BACKEND=wayland PHOTO_WALL_DISPLAY_HOST=1 PYTHONNOUSERSITE=1 PYTHONFAULTHANDLER=1 GST_REGISTRY=/tmp/gst-registry.bin",
        "UnsetEnvironment=PYTHONPATH PYTHONHOME LD_LIBRARY_PATH LD_PRELOAD GI_TYPELIB_PATH GST_PLUGIN_PATH GST_PLUGIN_PATH_1_0 GST_PLUGIN_SYSTEM_PATH GST_PLUGIN_SYSTEM_PATH_1_0",
    )


class SystemdAppProcessDriver:
    def __init__(self, roots: Path, store: BootStore, *, base_abi: str,
                 graphics_abi: str, plugin_abi: str, proc: Path = Path("/proc"),
                 cgroups: Path = Path("/sys/fs/cgroup"), images: Path = ROOT_IMAGES,
                 mounter: ImageMounter | None = None, sysfs: Path = Path("/sys"),
                 purposeful: Path = PURPOSEFUL_RESTART):
        self.roots, self.store, self.proc, self.sysfs = roots, store, proc, sysfs
        self.purposeful = purposeful
        self.cgroups, self.images = cgroups, images
        self.mounter = mounter if mounter is not None else SystemdImageMounter()
        self.abi = dict(base_abi=base_abi, graphics_abi=graphics_abi, plugin_abi=plugin_abi)
        # The last look found the app's unit not loaded (`_look`).
        self._unloaded = False

    def verify(self, environment: AppEnvironmentRefV2) -> bool:
        if environment.deb_name != APP_PACKAGE:
            raise ValueError("app_package_kind_mismatch")
        # C3 as amended (errata E-E2C-DR-2): the root is staged for this Node's measured ABI; the
        # image digest proved its tree at staging, so no walk here.
        mounted_root(self.roots, environment, images=self.images, mounter=self.mounter, **self.abi)
        return True

    def display_incarnation(self) -> str | None:
        """The running Weston's InvocationID; None unless the display unit is active with no job
        pending. A Weston with a restart or stop queued is on its way out (a signal range change
        stops the Player, then the controller, then Weston): a Player found absent then was not
        seen to exit under its own Weston (`appliance.apps.broker.restarted_on_purpose`)."""
        rows = systemctl_show(DISPLAY_UNIT, DISPLAY_PROPERTIES)
        if rows["ActiveState"] != "active" or rows["Job"] not in ("", "0"):
            return None
        return rows["InvocationID"] or None

    def launched(self) -> Launch | None:
        """The current launch: its epoch, the Weston incarnation and the boottime recorded when
        it was spawned (records are per boot, so every one carries `started_ms`), and the run
        `start` or `_adopt` observed, if any."""
        launch = self.store.read("launch")
        if launch is None:
            return None
        run = running_from(launch["running"]) if launch.get("running") else None
        return Launch(launch["epoch"], launch.get("display"), launch["started_ms"], run)

    def purposeful_restart(self) -> PurposefulRestart | None:
        """Display's mark (PURPOSEFUL_RESTART, written by photo-wall-display-signal.service
        before it restarts Weston): a regular file, never a symlink, at most 64 bytes, its text
        stripped. Anything else, absent included, is None; so is a mark whose display unit has failed
        (its start limit: no Weston is coming). Never raises."""
        mark = self._purposeful_mark()
        return None if mark is None or self._display_failed() else mark

    def _display_failed(self) -> bool:
        """Whether PID1 gave the display unit up; one that cannot be read now is not known to be."""
        try:
            return systemctl_show(DISPLAY_UNIT, DISPLAY_PROPERTIES)["ActiveState"] == "failed"
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    def _purposeful_mark(self) -> PurposefulRestart | None:
        try:
            descriptor = os.open(self.purposeful, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            return None
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                return None
            raw = os.read(descriptor, 65)
            if len(raw) > 64:
                return None
            return PurposefulRestart(raw.decode("ascii").strip())
        except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
            return None
        finally:
            os.close(descriptor)

    def unit_collected(self) -> bool:
        """PID1 unloaded the fixed unit name (after --collect) and no app or job remains."""
        return systemctl_show(UNIT)["LoadState"] == "not-found" and self.absent_and_quiescent()

    def select(self, environment: AppEnvironmentRefV2) -> None:
        self.verify(environment)
        self.store.write("selected", {"environment": primitive(environment)})

    def _look(self) -> dict[str, str]:
        """The app's unit as `systemctl show` states it, the broker's look every turn. Once a look
        found it not loaded (a run that ended and was collected, `systemd-run --collect`), later
        looks ask `unit_loaded` first and answer NOT_LOADED while PID1 still does not hold it, so a
        Player that stays down (issue #125) no longer has PID1 log a failed load ten times a second
        (issue #136). The answer is the one `systemctl show` gives for a name PID1 does not hold."""
        if self._unloaded and not unit_loaded(UNIT):
            return {name: NOT_LOADED.get(name, "") for name in APP_PROPERTIES}
        rows = systemctl_show(UNIT)
        self._unloaded = rows["LoadState"] == "not-found"
        return rows

    def _observe(self, environment: AppEnvironmentRefV2, operation_id: UUID,
                 epoch: int) -> RunningApp | None:
        rows = self._look()
        if rows["LoadState"] == "not-found" or (rows["ActiveState"] in ("inactive", "failed") and rows["MainPID"] == "0"):
            return None
        if rows["ActiveState"] in SETTLING_STATES:
            raise AppUnitSettling(rows["ActiveState"])
        if rows["ActiveState"] != "active":
            raise ValueError("app_process_ambiguous")
        return self._process_observation(rows, environment, operation_id, epoch)

    def _process_observation(self, rows: dict[str, str], environment: AppEnvironmentRefV2,
                             operation_id: UUID, epoch: int) -> RunningApp:
        root = self.roots / environment.environment_sha256 / "rootfs"
        if rows["RootDirectory"] != str(root) or not rows["ControlGroup"].startswith("/photowallapp.slice/"):
            raise ForeignAppUnit("app_process_ambiguous")
        pid = int(rows["MainPID"])
        ticks = read_proc_start_ticks(self.proc, pid)
        if ticks is None:
            raise ValueError("app_process_birth_unavailable")
        # Check the kernel cgroup, not just PID1's claimed MainPID; sample birth twice.
        cgroups = (self.proc / str(pid) / "cgroup").read_text().splitlines()
        if f"0::{rows['ControlGroup']}" not in cgroups or read_proc_start_ticks(self.proc, pid) != ticks:
            raise ValueError("app_process_cgroup_mismatch")
        if not process_root_matches(self.proc, pid, root):
            raise ValueError("app_process_root_mismatch")
        if systemctl_show(UNIT) != rows or read_proc_start_ticks(self.proc, pid) != ticks:
            raise ValueError("app_process_changed_during_observation")
        return RunningApp(environment, NodeProcessIdentity(pid, ticks, UUID(rows["InvocationID"])), epoch, operation_id)

    def current(self) -> RunningApp | None:
        """The launch's app, observed; None when absent. A run of the launch's root, cgroup and
        environment that is not the recorded process is adopted (`_adopt`), never an error; a unit
        that is not the launch's, or one with no launch, raises ForeignAppUnit."""
        launch = self.store.read("launch")
        if launch is None:
            rows = self._look()
            if rows["LoadState"] == "not-found" or (rows["MainPID"] == "0" and rows["ActiveState"] in ("inactive", "failed")):
                return None
            raise ForeignAppUnit("untracked_app_process")
        running = running_from(launch["running"]) if launch.get("running") else None
        result = self._observe(AppEnvironmentRefV2(**launch["environment"]), UUID(launch["operation_id"]), launch["epoch"])
        if running is not None and result is not None and running.process != result.process:
            return self._adopt(launch, result)
        return result

    def _adopt(self, launch: dict, observed: RunningApp) -> RunningApp:
        """A run the broker did not spawn, of its launch's root, cgroup and environment (`_observe`
        proved them): the broker's own app, so it becomes the current launch, a new epoch with its
        identity, the running Weston and now as its start, and its exit judged like any other.
        UX over strictness: the wall keeps its picture. Nothing in the base starts the unit
        (`app_unit_properties`); this keeps a stray start, a manual one included, harmless."""
        adopted = replace(observed, app_epoch=launch["epoch"] + 1)
        self.store.write("launch", {**launch, "epoch": adopted.app_epoch, "running": primitive(adopted),
                                    "display": self.display_incarnation(), "started_ms": boottime_ms()})
        LOG.warning("broker: adopted an app run it did not start (pid %d, launch epoch %d)",
                    adopted.process.pid, adopted.app_epoch)
        return adopted

    def stop_foreign(self) -> None:
        """Ask PID1 to stop whatever runs under the app's unit name (a ForeignAppUnit), without
        waiting; later turns observe the stop, and nothing starts in its place."""
        _ask_stop()

    def stop(self) -> None:
        """Ask PID1 to stop the launch's run, without waiting (a person's restart,
        `AppEffectBroker.restart`); later turns observe the stop. A unit PID1 no longer holds
        (it exited and was collected between the broker's look and this ask) is no fault."""
        try:
            _ask_stop()
        except subprocess.CalledProcessError:
            if systemctl_show(UNIT)["LoadState"] != "not-found":
                raise

    def absent_and_quiescent(self) -> bool:
        if self.current() is not None:
            return False
        job = subprocess.run(["/usr/bin/systemctl", "show", UNIT, "--property=Job", "--value"],
                             check=True, capture_output=True, text=True, timeout=5).stdout.strip()
        return job in ("", "0") and self.current() is None

    def quiescent(self, expected: RunningApp) -> bool:
        if self.current() != expected:
            return False
        job = subprocess.run(["/usr/bin/systemctl", "show", UNIT, "--property=Job", "--value"],
                             check=True, capture_output=True, text=True, timeout=5).stdout.strip()
        return job in ("", "0") and self.current() == expected

    def _cgroup_empty(self, control_group: str) -> bool:
        group = self.cgroups / control_group.lstrip("/")
        try:
            events = dict(line.split() for line in (group / "cgroup.events").read_text().splitlines())
            return events.get("populated") == "0"
        except FileNotFoundError:
            if group.exists():
                raise ValueError("app_stop_cgroup_evidence_missing")
            return True  # A removed cgroup subtree cannot retain children.

    def _stop_sample(self, expected: RunningApp, control_group: str) -> bool:
        """Stopping is pending; only stable unit, process and cgroup absence completes."""
        try:
            rows = systemctl_show(UNIT)
        except ValueError as error:
            if str(error) == "process_invocation_missing":
                return False  # An unavailable identity never proves terminal absence.
            raise
        root = str(self.roots / expected.environment.environment_sha256 / "rootfs")
        if (rows["InvocationID"] and rows["InvocationID"] != str(expected.process.invocation_id)
                or rows["RootDirectory"] and rows["RootDirectory"] != root
                or rows["ControlGroup"] and rows["ControlGroup"] != control_group
                or rows["MainPID"] not in ("0", str(expected.process.pid))):
            raise ValueError("app_stop_identity_changed")
        terminal = rows["MainPID"] == "0" and (rows["LoadState"] == "not-found" or
            rows["ActiveState"] in ("inactive", "failed"))
        if terminal:
            if read_proc_start_ticks(self.proc, expected.process.pid) == expected.process.start_ticks:
                return False
            if not self._cgroup_empty(control_group):
                return False
            return self.absent_and_quiescent() and systemctl_show(UNIT) == rows
        if rows["ActiveState"] not in ("active", "deactivating"):
            raise ValueError("app_stop_identity_changed")
        # PID1 may clear fields during teardown; surviving identities were checked.
        if rows["ActiveState"] == "deactivating" and any(
                not rows[key] for key in ("InvocationID", "RootDirectory", "ControlGroup")):
            return False
        if rows["MainPID"] == "0" and rows["ActiveState"] == "deactivating":
            return False
        if rows["MainPID"] != str(expected.process.pid):
            raise ValueError("app_stop_identity_changed")
        try:
            observed = self._process_observation(rows, expected.environment,
                                                 expected.operation_id, expected.app_epoch)
        except FileNotFoundError:
            return False
        except ValueError as error:
            if str(error) in ("app_process_birth_unavailable", "app_process_changed_during_observation"):
                return False
            if (str(error) in ("app_process_root_mismatch", "app_process_cgroup_mismatch")
                    and read_proc_start_ticks(self.proc, expected.process.pid) is None):
                return False
            raise
        if observed != expected:
            raise ValueError("app_stop_identity_changed")
        return False

    def _await_unit_unloaded(self, previous: dict | None) -> None:
        """Wait for PID1's asynchronous collection before reusing the fixed name."""
        expected = running_from(previous["running"]) if previous and previous.get("running") else None
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.current() is not None:
                raise ValueError("app_already_running")
            rows = systemctl_show(UNIT)
            if rows["MainPID"] != "0" or rows["ActiveState"] not in ("inactive", "failed"):
                raise ValueError("app_stop_identity_changed")
            if previous is not None and expected is None:
                root = str(self.roots / previous["environment"]["environment_sha256"] / "rootfs")
                if (rows["RootDirectory"] and rows["RootDirectory"] != root
                        or rows["ControlGroup"] and rows["ControlGroup"] != "/photowallapp.slice/" + UNIT):
                    raise ValueError("app_stop_identity_changed")
            if expected is not None:
                absent = self._stop_sample(expected, "/photowallapp.slice/" + UNIT)
            elif rows["LoadState"] == "not-found":
                absent = self._cgroup_empty("/photowallapp.slice/" + UNIT) and self.absent_and_quiescent()
            elif previous is not None:
                # An exec failure may leave only our durable launch intent before
                # --collect unloads the unit. Wait; never manufacture an identity.
                absent = False  # Loaded intent-only units can never authorize spawn.
            else:
                raise ValueError("untracked_app_process")
            if absent and rows["LoadState"] == "not-found" and systemctl_show(UNIT) == rows:
                return
            time.sleep(0.05)
        raise ValueError("app_previous_unit_not_unloaded")

    def start(self, environment: AppEnvironmentRefV2, operation_id: UUID) -> RunningApp:
        if self.current() is not None:
            raise ValueError("app_already_running")
        if self.store.read("selected") != {"environment": primitive(environment)}:
            raise ValueError("app_selection_mismatch")
        self.verify(environment)
        previous = self.store.read("launch")
        self._await_unit_unloaded(previous)
        epoch = previous["epoch"] + 1 if previous else 1
        # Read before the spawn, and made the Weston the run is under once a look sees it
        # (`_run_under`): a run cut short before any look stays the victim of the Weston up here.
        launch = {"environment": primitive(environment), "operation_id": str(operation_id),
                  "epoch": epoch, "running": None, "display": self.display_incarnation(),
                  "started_ms": boottime_ms()}
        self.store.write("launch", launch)
        root = self.roots / environment.environment_sha256 / "rootfs"
        # All paths visible to the process are inside RootDirectory except these exact
        # base-selected read-only IPC/config binds and this Node's granted device nodes.
        # No host /usr, libraries or plugins.
        properties = app_unit_properties(root, player_device_grants(self.sysfs))
        command = ["/usr/bin/systemd-run", "--quiet", "--collect", "--unit=" + UNIT, "--service-type=exec"]
        for prop in properties:
            command.extend(("--property", prop))
        command.extend(("--", environment.entry_point))
        subprocess.run(command, check=True, timeout=15, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env={"PATH": "/usr/bin", "LANG": "C"})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                observed = self._observe(environment, operation_id, epoch)
            except (ValueError, FileNotFoundError):
                observed = None
            if observed is not None:
                display = self._run_under(observed, environment, operation_id, epoch, launch["display"])
                self.store.write("launch", {**launch, "display": display, "running": primitive(observed)})
                return observed
            time.sleep(0.05)
        raise ValueError("app_start_outcome_unknown")

    def _run_under(self, observed: RunningApp, environment: AppEnvironmentRefV2, operation_id: UUID,
                   epoch: int, at_spawn: str | None) -> str | None:
        """The Weston incarnation the run `start` just saw is under: the one settled while the same
        run is seen again (a run never outlives its Weston, StopPropagatedFrom=), else `at_spawn`.
        A spawn that met a queued Weston restart (no Weston settled at the spawn: `at_spawn` None)
        waits it out (After=; a restart job orders like a stop) and runs under the new Weston,
        whose next purposeful restart must name this launch (`broker.taken_by_display`)."""
        try:
            display = self.display_incarnation()
            again = self._observe(environment, operation_id, epoch)
        except (OSError, ValueError, subprocess.SubprocessError):
            return at_spawn
        return display if display is not None and again == observed else at_spawn
