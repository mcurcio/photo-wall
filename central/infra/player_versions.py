"""A version per Node over PostgreSQL (Q2 A, 2026-10-16: "No stored wall-wide release; Central keeps only
a version per Pi"): `PgPlayerVersions` implements central/content_catalog/ports.py PlayerVersions,
the one writer and reader of each Node's version (its `devices` row's version columns, migration 121).

A Node's version is a release tag naming one deployment (its `node_releases` row's). A Node with no version yet is offered the newest ready stable release
(`boot_policy.newest_ready_stable`) at its first boot, and that offer records it as the Node's version
(decided once, where the first offer is made): after that a Node's version changes only through Install
or Update the wall, never because a newer release became ready (0010: no auto-advance), or goes back to
the last one the Node ran well on (`proven_deployment_id`) when it does not come up on this one (decision
0053: `go_back` for a Node that is heard, `boot_deployment_in` for one that keeps starting without ever
running well); the keep set holds both. Install sets one Node's version (its old one becomes its previous), queues the
download (a Prefetch in the same transaction: the version is now part of the keep set,
`boot_policy.kept`), and reboots that Node once the release is ready: at once when it already is, else at
the worker's next `advance_installs` after it is. The reboot (central/fleet/pi_reboot.py
`queue_reboot_in`) is queued in the transaction that sets `install = 'restarting'` and names it
(`install_request_id`), so an Install that rolls back queues none; while another reboot of the Node is
queued, the install stays `downloading` until the next look. It ends with its reboot (decision 0038), by
what the Node states of itself alone: started again on the version, on another one (the reboot then says
`other_version`), or never to start again for it (not delivered, not possible); or without a word from it
past the reboot's one limit (`late`: an older release states no boot, so nothing else would end it). The
version stays in each case: the Node's next boot offer carries it. `InstallEnds` wakes the look that ends it when a Node's
statement is recorded. Update the wall sets every enrolled Node's version in one transaction and restarts
none (the console's rollout does).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from central.actor import Actor
from central.content_catalog.boot_policy import (
    install_restarting,
    newest_first,
    newest_ready_stable,
)
from central.content_catalog.catalog import device_id_for_serial
from central.content_catalog.deployment import parse_node_deployment
from central.content_catalog.ports import StableDeployment, VersionRefused
from central.db import Database
from central.fleet.device_fence import fence_in
from central.fleet.models import FleetError
from central.fleet.node_bus_hub import enrolled_devices_in
from central.fleet.node_bus_presence import bus_links_in, node_reach
from central.fleet.node_layers import heard_node_in
from central.fleet.pi_reboot import (
    NODE_REBOOT_SECONDS,
    REASON_MAX,
    RebootStateName,
    queue_reboot_in,
    reboot_in,
)
from central.fleet.version_proof import TRIES, WentBackBecause
from central.infra.node_releases import (
    PgNodeReleaseRecords,
    deployment_jobs,
    tag_deployments_in,
)
from central.infra.release_wakes import notify_releases_in
from central.infra.transactions import PgTransaction, pg_connection
from central.kernel.job_types import Prefetch
from central.kernel.ports import AssetReadiness
from central.kernel.publishing import Publisher
from contracts.central_api import (
    InstallProgress,
    InstallRefusal,
    InstallStarted,
    PiVersion,
    Versions,
)
from contracts.node_state import HOST_LINE, HOST_NODE_KEY
from contracts.time import Clock
from nodeapi.buffers import KV_OPERATION_HEADER, state_prefix, state_stream
from nodeapi.pull import Read

log = logging.getLogger(__name__)

# How a reboot stands once its install is over. A late one is: the Node may run the version and never say
# so (a release from before it stated its boot). Its reboot goes on being read, and may still end.
_ENDED = frozenset({RebootStateName.DONE, RebootStateName.FAILED, RebootStateName.LATE})


@dataclass(frozen=True, slots=True)
class WentBack:
    """Central put a Node back to the last version it ran well on (decision 0053): `version` is the one
    that did not come up, `at` Central's clock."""
    version: str
    at: float
    because: WentBackBecause


@dataclass(frozen=True, slots=True)
class PiVersionRow:
    """One enrolled Node's version as Central keeps it: its serial and device, the release tag it boots
    next (None: no release is ready), whether Central keeps one for it, its previous tag, an install's
    progress, the deployment its version names (None: none), and the version it went back from since a version
    was last chosen for it (None: it did not)."""
    serial: str
    device_id: str
    version: str | None
    chosen: bool
    previous: str | None
    install: InstallProgress | None
    deployment_id: UUID | None
    went_back: WentBack | None = None


@dataclass(frozen=True, slots=True)
class PiVersions:
    """Every enrolled Node's version, and the release a Node with no version boots (None: none ready)."""
    pis: tuple[PiVersionRow, ...]
    default: StableDeployment | None


def default_deployment_in(conn: Any, clock: Clock, readiness: AssetReadiness) -> StableDeployment | None:
    """The release a Node with no version boots: the newest ready stable release
    (`boot_policy.newest_ready_stable`, readiness asked lazily, newest first)."""
    tx = PgTransaction(conn)
    return newest_ready_stable((row, readiness.readiness(tx, row.jobs, wanted=True))
                               for row in PgNodeReleaseRecords(clock).stable_deployments(tx))


def pi_versions_in(conn: Any, clock: Clock, readiness: AssetReadiness) -> PiVersions:
    """Every enrolled Node's version, read in the caller's transaction (the ONE read: the hub's
    `versions`, the console's Releases page and Update the wall answer from it)."""
    tags = _tags_by_deployment(tag_deployments_in(conn))
    default = default_deployment_in(conn, clock, readiness)
    rows = {row["device_id"]: row for row in conn.execute(
        "SELECT device_id, deployment_id, previous_deployment_id, install, went_back_from, went_back_at, "
        "went_back_because FROM devices "
        "WHERE deployment_id IS NOT NULL").fetchall()}
    pis = []
    for serial, device_id in sorted(enrolled_devices_in(conn).items()):
        row = rows.get(device_id)
        if row is None:
            pis.append(PiVersionRow(serial, device_id, None if default is None else default.tag, False, None, None,
                                    None if default is None else UUID(default.deployment_id)))
            continue
        previous = row["previous_deployment_id"]
        pis.append(PiVersionRow(serial, device_id, tags.get(row["deployment_id"]), True,
                                None if previous is None else tags.get(previous), row["install"],
                                row["deployment_id"], _went_back(row, tags)))
    return PiVersions(tuple(pis), default)


def _went_back(row: Any, tags: Mapping[UUID, str]) -> WentBack | None:
    tag = tags.get(row["went_back_from"])
    return None if tag is None else WentBack(tag, float(row["went_back_at"]), row["went_back_because"])


def went_back_in(conn: Any, since: float) -> dict[str, WentBack]:
    """device id -> what it went back from, for each Node Central put back at or after `since`, in the
    caller's transaction."""
    rows = conn.execute("SELECT device_id, went_back_from, went_back_at, went_back_because FROM devices "
                        "WHERE went_back_at >= %s AND retired_at IS NULL", (since,)).fetchall()
    tags = _tags_by_deployment(tag_deployments_in(conn)) if rows else {}
    return {row["device_id"]: found for row in rows if (found := _went_back(row, tags)) is not None}


def unproven_in(conn: Any) -> dict[str, tuple[UUID, str]]:
    """device id -> its chosen version and how the Node would state it (its base's tag, each release's own:
    0010), for each Node that has not run well on it yet, in the caller's transaction."""
    return {row["device_id"]: (row["deployment_id"], parse_node_deployment(bytes(row["deployment_document"])).base.tag)
            for row in conn.execute(
                "SELECT d.device_id, d.deployment_id, r.deployment_document FROM devices d "
                "JOIN node_releases r ON r.deployment_id = d.deployment_id "
                "WHERE d.retired_at IS NULL AND d.proven_deployment_id IS DISTINCT FROM d.deployment_id").fetchall()}


def installs_in(conn: Any) -> dict[str, tuple[InstallProgress, float]]:
    """device id -> the progress of the install on that Node now and when that step began, for every
    Node with one, in the caller's transaction: the `install` column and the row's `changed_at`
    (Central's clock; while a Node has an install, only the install's own steps write its row: `_set_in`
    and `advance_installs`), with none of `pi_versions_in`'s release reads (a Frame's status,
    central/infra/frame_status_store.py)."""
    return {row["device_id"]: (row["install"], float(row["changed_at"])) for row in conn.execute(
        "SELECT device_id, install, changed_at FROM devices WHERE install IS NOT NULL AND retired_at IS NULL"
    ).fetchall()}


def installs_restarting_in(conn: Any, now: float) -> frozenset[str]:
    """The devices an install is restarting at `now` (Central's clock, the one its steps are stamped
    by), in the caller's transaction: each a reboot, so for as long as one may take."""
    return frozenset(device_id for device_id, (install, since) in installs_in(conn).items()
                     if install_restarting(install, since, now, allowed=NODE_REBOOT_SECONDS))


def _tags_by_deployment(deployments: Mapping[str, UUID]) -> dict[UUID, str]:
    """deployment -> the newest tag naming it."""
    found: dict[UUID, str] = {}
    for tag in newest_first(deployments):
        found.setdefault(deployments[tag], tag)
    return found


def _enrolled_in(conn: Any, device_id: str) -> bool:
    return device_id in enrolled_devices_in(conn).values()


def _deployment_of(conn: Any, version: str) -> UUID:
    """The deployment `version` names: VersionRefused(UNKNOWN_VERSION) for a tag Central never
    observed, VersionRefused(NOT_DEPLOYABLE) for one with no good manifest."""
    row = conn.execute("SELECT deployment_id FROM node_releases WHERE tag=%s", (version,)).fetchone()
    if row is None:
        raise VersionRefused(InstallRefusal.UNKNOWN_VERSION)
    if row["deployment_id"] is None:
        raise VersionRefused(InstallRefusal.NOT_DEPLOYABLE)
    return row["deployment_id"]


class PgPlayerVersions:
    """PlayerVersions over one Database."""

    def __init__(self, db: Database, clock: Clock, readiness: AssetReadiness, publisher: Publisher | None) -> None:
        self._db = db
        self._clock = clock
        self._readiness = readiness
        self._publisher = publisher

    def versions(self) -> Versions:
        with self._db.read_snapshot() as conn:
            found = pi_versions_in(conn, self._clock, self._readiness)
        return Versions(pis={pi.serial: PiVersion(version=pi.version, chosen=pi.chosen, install=pi.install)
                             for pi in found.pis})

    def install(self, serial: str, version: str, *, by: Actor) -> InstallStarted:
        device_id = device_id_for_serial(serial)
        with self._db.transaction() as conn:
            if device_id is None or fence_in(conn, device_id, "act").standing().kind != "active" \
                    or not _enrolled_in(conn, device_id):
                raise VersionRefused(InstallRefusal.UNKNOWN_PLAYER)
            deployment = _deployment_of(conn, version)
            row = conn.execute("SELECT deployment_id, install_request_id FROM devices WHERE device_id=%s FOR UPDATE",
                               (device_id,)).fetchone()
            if row["deployment_id"] == deployment and self._restarting(conn, device_id, row["install_request_id"]):
                return InstallStarted(serial=serial, version=version, install="restarting")   # this very one, under way
            request_id = self._reboot(conn, device_id, deployment, by) if self._ready(conn, deployment) else None
            install: InstallProgress = "downloading" if request_id is None else "restarting"
            self._set_in(conn, device_id, deployment, install, by, request_id=request_id)
        return InstallStarted(serial=serial, version=version, install=install)

    def set_wall_version(self, version: str, *, by: Actor) -> Versions:
        with self._db.transaction() as conn:
            deployment = _deployment_of(conn, version)
            for device_id in sorted(enrolled_devices_in(conn).values()):
                self._set_in(conn, device_id, deployment, None, by)
        return self.versions()

    def boot_deployment_in(self, tx: Any, serial: str) -> str | None:
        """The deployment `serial`'s boot is offered. A Node with no version yet gets the newest ready
        stable release, recorded here as its version in the offer's own transaction. One that has started
        `TRIES` times on its version and never ran well on it gets the last version it did run well on."""
        conn = pg_connection(tx)
        device_id = device_id_for_serial(serial)
        if device_id is None:
            return None
        row = conn.execute("SELECT deployment_id, proven_deployment_id, version_changed_at, starts_counted_from FROM devices "
                           "WHERE device_id=%s", (device_id,)).fetchone()
        if row is None:
            return None
        if row["deployment_id"] is not None:
            return str(self._never_ran_well_in(conn, device_id, row) or row["deployment_id"])
        default = default_deployment_in(conn, self._clock, self._readiness)
        if default is None:
            return None
        now = self._clock.utc()
        conn.execute("UPDATE devices SET deployment_id=%s, version_changed_at=%s, changed_at=%s, changed_by='node' "
                     "WHERE device_id=%s", (UUID(default.deployment_id), now, now, device_id))
        notify_releases_in(conn)
        return default.deployment_id

    def _never_ran_well_in(self, conn: Any, device_id: str, row: Any) -> UUID | None:
        """The version this boot goes back to, written here; None: it starts the one chosen for it. The
        starts are counted anew after one that says nothing of the release: made before Central had it
        downloaded, or in the name of a Node Central hears running (a boot request proves nobody)."""
        proven = row["proven_deployment_id"]
        if proven is None or proven == row["deployment_id"]:
            return None
        running = node_reach(bus_links_in(conn, (device_id,))[device_id]) == "online"
        if running or not self._ready(conn, row["deployment_id"]):
            now = self._clock.utc()
            conn.execute("UPDATE devices SET starts_counted_from=%s, changed_at=%s, changed_by='node' WHERE device_id=%s",
                         (now, now, device_id))
            return None
        tries = conn.execute(
            "SELECT count(*) AS n FROM node_boot_offers WHERE device_id=%s AND offer_payload IS NOT NULL "
            "AND created_at >= %s AND created_at > coalesce(%s, '-infinity'::float8)",
            (device_id, row["version_changed_at"], row["starts_counted_from"])).fetchone()["n"]
        if tries < TRIES or not self._ready(conn, proven):
            return None
        self._went_back_in(conn, device_id, proven, "never_started", None, None)
        return proven

    def proved(self, device_id: str, deployment: UUID) -> bool:
        """The Node runs well on `deployment`: the version to go back to from now on. False: another version
        was chosen meanwhile."""
        with self._db.transaction() as conn:
            fence_in(conn, device_id, "act")
            return bool(conn.execute(
                "UPDATE devices SET proven_deployment_id=deployment_id, changed_at=%s, changed_by='central' "
                "WHERE device_id=%s AND deployment_id=%s AND install IS NULL AND proven_deployment_id IS DISTINCT FROM deployment_id",
                (self._clock.utc(), device_id, deployment)).rowcount)

    def go_back(self, device_id: str, deployment: UUID, because: WentBackBecause) -> bool:
        """The Node did not come up on `deployment`: choose the version it last ran well on and restart it
        onto that, by an Install's own steps. False: it ran well on none, or another version was chosen
        meanwhile."""
        with self._db.transaction() as conn:
            if fence_in(conn, device_id, "act").standing().kind != "active":
                return False
            row = conn.execute("SELECT deployment_id, proven_deployment_id FROM devices WHERE device_id=%s FOR UPDATE",
                               (device_id,)).fetchone()
            proven = row["proven_deployment_id"]
            if row["deployment_id"] != deployment or proven is None or proven == deployment:
                return False
            request_id = self._reboot(conn, device_id, proven, "central") if self._ready(conn, proven) else None
            self._went_back_in(conn, device_id, proven, because, "downloading" if request_id is None else "restarting", request_id)
        return True

    def _went_back_in(self, conn: Any, device_id: str, proven: UUID, because: WentBackBecause,
                      install: InstallProgress | None, request_id: str | None) -> None:
        """No `previous`: Undo must never offer the version that did not come up."""
        now = self._clock.utc()
        conn.execute(
            "UPDATE devices SET went_back_from=deployment_id, went_back_at=%(now)s, went_back_because=%(because)s, "
            "deployment_id=%(proven)s, previous_deployment_id=NULL, install=%(install)s, install_request_id=%(request_id)s, "
            "version_changed_at=%(now)s, starts_counted_from=NULL, changed_at=%(now)s, changed_by='central' WHERE device_id=%(device)s",
            {"now": now, "because": because, "proven": proven, "install": install, "request_id": request_id, "device": device_id})
        log.warning("%s did not come up on its version (%s): it goes back to the last one it ran well on", device_id, because)
        notify_releases_in(conn)
        if self._publisher is not None:
            self._publisher.publish(Prefetch(), within=PgTransaction(conn))

    def advance_installs(self) -> None:
        with self._db.transaction() as conn:
            pis = [row["device_id"] for row in conn.execute(
                "SELECT device_id FROM devices WHERE install IS NOT NULL AND retired_at IS NULL ORDER BY device_id"
            ).fetchall()]
        for device_id in pis:
            try:
                with self._db.transaction() as conn:      # one per Node: a transaction holds one device fence
                    self._advance_in(conn, device_id)
            except FleetError as busy:                    # its fence is held: the next look moves it on
                log.info("install on %s: %s, left to the next look", device_id, busy.code)

    def _advance_in(self, conn: Any, device_id: str) -> None:
        """Move one Node's install on, if it can."""
        if fence_in(conn, device_id, "act").standing().kind != "active":
            return
        row = conn.execute("SELECT deployment_id, install, install_request_id FROM devices WHERE device_id=%s FOR UPDATE",
                           (device_id,)).fetchone()
        if row["install"] == "downloading" and self._ready(conn, row["deployment_id"]):
            request_id = self._reboot(conn, device_id, row["deployment_id"], "central")
            if request_id is None:
                return
            install: InstallProgress | None = "restarting"
        elif row["install"] == "restarting" and self._ended(conn, device_id, row["install_request_id"]):
            install, request_id = None, None
        else:
            return
        conn.execute("UPDATE devices SET install=%s, install_request_id=%s, changed_at=%s, changed_by='central' "
                     "WHERE device_id=%s", (install, request_id, self._clock.utc(), device_id))
        notify_releases_in(conn)

    def _set_in(self, conn: Any, device_id: str, deployment: UUID, install: InstallProgress | None,
                by: Actor, *, request_id: str | None = None) -> None:
        """Set one Node's version; its old one becomes its previous when it differs (a Node that never
        booted has none: its first offer records its version); the download is queued in the same
        transaction."""
        conn.execute(
            "UPDATE devices SET previous_deployment_id=CASE WHEN deployment_id <> %(deployment)s "
            "THEN deployment_id ELSE previous_deployment_id END, deployment_id=%(deployment)s, "
            "install=%(install)s, install_request_id=%(request_id)s, version_changed_at=%(now)s, starts_counted_from=NULL, "
            "went_back_from=NULL, went_back_at=NULL, went_back_because=NULL, "
            "changed_at=%(now)s, changed_by=%(by)s "
            "WHERE device_id=%(device)s",
            {"device": device_id, "deployment": deployment, "install": install, "now": self._clock.utc(),
             "by": by, "request_id": request_id})
        notify_releases_in(conn)
        if self._publisher is not None:
            self._publisher.publish(Prefetch(), within=PgTransaction(conn))

    def _ready(self, conn: Any, deployment: UUID) -> bool:
        jobs = deployment_jobs(conn, [deployment]).get(deployment, frozenset())
        return self._readiness.readiness(PgTransaction(conn), jobs, wanted=True).state == "ready"

    def _restarting(self, conn: Any, device_id: str, request_id: str | None) -> bool:
        """Whether the reboot that carries the Node's install is still under way (None: it has none)."""
        return request_id is not None and not self._ended(conn, device_id, request_id)

    def _ended(self, conn: Any, device_id: str, request_id: str) -> bool:
        """Whether the reboot that carries an install is over for it (`_ENDED`); one no longer kept (a
        week old) states nothing any more, so it is too."""
        reboot = reboot_in(conn, device_id, request_id)
        return reboot is None or reboot.state in _ENDED

    def _reboot(self, conn: Any, device_id: str, deployment: UUID, by: Actor) -> str | None:
        """Queue the Node's reboot onto `deployment` in the caller's transaction: its request id, or
        None while another reboot of the Node is queued (or with no publisher: tests). It names the boot the
        Node states now and the version its next must, the deployment's base's tag; a Node Central does not
        hear names none, so it is not asked and takes its version at its next boot."""
        if self._publisher is None:
            return None
        release = conn.execute("SELECT tag, deployment_document FROM node_releases WHERE deployment_id=%s",
                               (deployment,)).fetchone()
        node, request_id = heard_node_in(conn, device_id), str(uuid4())
        queued = queue_reboot_in(conn, self._publisher, device_id, request_id=request_id, by=by,
                                 reason=f"install:{release['tag']}"[:REASON_MAX], boot="" if node is None else node.boot,
                                 version=parse_node_deployment(bytes(release["deployment_document"])).base.tag)
        return request_id if queued == "queued" else None


_HOST_STATE_STREAM = state_stream(HOST_LINE)
_HOST_NODE_SUBJECT = state_prefix(HOST_LINE) + HOST_NODE_KEY


class InstallEnds:
    """A RecordJudge for the host line's state bucket: when a Node whose install is `restarting` has a
    new statement of its Node recorded (`node`), the commit that records it sends `notify_releases_in`,
    so the worker's next FleetHub look (its `advance_installs`) ends the install as soon as the Node
    states its new boot, not at the look's ceiling."""

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None:
        if stream != _HOST_STATE_STREAM or not any(
                item.subject == _HOST_NODE_SUBJECT and not (item.headers or {}).get(KV_OPERATION_HEADER)
                for item in items):
            return
        if conn.execute("SELECT 1 FROM devices WHERE device_id=%s AND install='restarting'",
                        (device_id,)).fetchone() is not None:
            notify_releases_in(conn)


__all__ = ["InstallEnds", "PgPlayerVersions", "PiVersionRow", "PiVersions", "WentBack", "default_deployment_in", "installs_in",
           "pi_versions_in", "went_back_in"]
