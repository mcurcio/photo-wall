"""The node release read: every observed release, what it became, whether it is downloaded, and every
enrolled Pi's version (the console's Releases page, by version per Pi, Q2 A, 2026-10-16;
central/content_catalog/views.py ReleasesView).

Releases are observed and ingested by the release sync (`central/content_catalog/sync.py`): each
valid one is already a deployment. Readiness is derived on read by the one readiness check
(`AssetReadiness`): nothing here stores "cached". Each Pi's version is the one read
(central/infra/player_versions.py `pi_versions_in`) the boot offer and Central's hub answer from.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from central.content_catalog.boot_policy import newest_first
from central.content_catalog.views import PlayerVersionView, ReleasesView, ReleaseView, WentBackView
from central.db import Database
from central.fleet.node_layers import kept_nodes_in
from central.fleet.node_names import node_names_in
from central.infra.node_releases import deployment_jobs, wanted_deployments
from central.infra.player_versions import pi_versions_in
from central.infra.transactions import PgTransaction
from central.kernel.ports import AssetReadiness
from contracts.node_release import parse_node_release
from contracts.time import Clock

MAX_RELEASES = 100


class NodeReleaseCatalog:
    def __init__(self, db: Database, clock: Clock, *, readiness: AssetReadiness) -> None:
        self.db, self.clock = db, clock
        self.readiness = readiness

    def view(self) -> ReleasesView:
        """The Releases page under ONE read-only snapshot (no lock taken): one row per observed tag
        (newest release first, at most MAX_RELEASES) with its deployment's base and app, whether it is
        in the window and its readiness; every enrolled Pi's version (`pi_versions_in`) with the
        release it states it runs (`running`, its own statement's `version`); and `default`, the release a
        Pi with no version boots."""
        with self.db.read_snapshot() as conn:
            read_at = self.clock.utc()
            observed = conn.execute(
                "SELECT tag,is_prerelease,problem,manifest_sha256,document,discovered_at,deployment_id "
                "FROM node_releases").fetchall()
            # Every observed tag is semver (the origin skips any other).
            observed = newest_first(observed, lambda row: row["tag"])[:MAX_RELEASES]
            wanted = wanted_deployments(conn)
            window = {deployment for _, deployment in wanted.window}
            rows = [(row, row["deployment_id"]) for row in observed]
            jobs = deployment_jobs(conn, [deployment for _, deployment in rows if deployment is not None])
            tx = PgTransaction(conn)
            releases = []
            for row, deployment in rows:
                readiness = None if deployment is None else self.readiness.readiness(
                    tx, jobs.get(deployment, frozenset()), wanted=deployment in wanted.deployments)
                releases.append(_release(row, deployment, deployment in window, readiness))
            versions = pi_versions_in(conn, self.clock, self.readiness)
            nodes, names = kept_nodes_in(conn), node_names_in(conn)
        running = {device_id: stated.version for device_id, (_, stated) in nodes.items()}
        return ReleasesView(
            read_at=read_at, releases=tuple(releases),
            players=tuple(PlayerVersionView(
                serial=pi.serial, device_id=pi.device_id, name=names[pi.device_id].called, version=pi.version,
                chosen=pi.chosen, previous=pi.previous, install=pi.install, running=running.get(pi.device_id),
                went_back=None if pi.went_back is None else WentBackView(
                    version=pi.went_back.version, at=pi.went_back.at, because=pi.went_back.because))
                for pi in versions.pis),
            default=None if versions.default is None else versions.default.tag)


def _release(row: Any, deployment: UUID | None, in_window: bool, readiness) -> ReleaseView:
    base_tag = app = None
    if row["manifest_sha256"] is not None:
        release = parse_node_release(bytes(row["document"]))
        base_tag = release.base.tag
        app = release.app_environment.environment_sha256 if release.app_environment else None
    return ReleaseView(
        version=row["tag"], stable=not row["is_prerelease"], problem=row["problem"],
        deployment_id=None if deployment is None else str(deployment),
        base_tag=base_tag,
        app_environment_sha256=app, in_window=in_window,
        readiness=None if readiness is None else readiness.state,
        readiness_reason=None if readiness is None else readiness.reason,
        missing_bytes=0 if readiness is None else readiness.missing_bytes,
        discovered_at=row["discovered_at"])
