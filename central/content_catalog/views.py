"""The console's Releases page, by version per Node (Q2 A, 2026-10-16): its read and its bodies.

| Method | Path | Body | Answer | Refusals ({"error": code}) |
|---|---|---|---|---|
| GET | /v1/operator/releases | | ReleasesView | |
| PUT | /v1/operator/releases/wall | VersionChoice | ReleasesView | 404 unknown_version, 409 not_deployable |
| POST | /v1/operator/players/{serial}/install | VersionChoice | contracts.central_api InstallStarted | 404 unknown_player, 404 unknown_version, 409 not_deployable |

Update the wall (PUT .../wall) sets every Node's version and restarts none: the console's rollout
reboots each Player in turn. Install (POST .../install) is Central's `installPlayer`, the same service
Home Assistant's door calls: it sets that one Node's version, downloads it, then restarts that Node.
Each route takes the operator `admin` dependency; the routes are central/fleet/node_routes.py's.
"""
from __future__ import annotations

from typing import Annotated

from pydantic import Field

from central.content_catalog.boot_policy import WentBackBecause
from contracts.central_api import InstallProgress, ReadinessState, ReleaseTag, Serial
from contracts.models import Digest, Identifier, Instant, Model


class ReleaseView(Model):
    """One release Central observed, newest first: `problem` says why it cannot be deployed (None:
    deployable); `deployment_id` is the deployment it became, the id a Stage names (None while
    rejected); `base_tag` and `app_environment_sha256` are its deployment's (None while rejected,
    or a release with no app); `in_window` when it is among the newest stable releases Central keeps
    downloaded; its readiness now (None: not deployable)."""
    version: ReleaseTag
    stable: bool
    problem: str | None
    deployment_id: Identifier | None
    base_tag: Annotated[str, Field(max_length=128)] | None
    app_environment_sha256: Digest | None
    in_window: bool
    readiness: ReadinessState | None
    readiness_reason: str | None
    missing_bytes: int = Field(ge=0)
    discovered_at: Instant | None


class WentBackView(Model):
    """Central put the Node back to the last version it ran well on, because it did not come up on
    `version` (decision 0053). `because`: its Player stopped or never answered (`player_down`), could not
    draw, was still starting long past the time a start may take (`start_unfinished`), or the Node started
    and never ran well, twice (`never_started`)."""
    version: ReleaseTag
    at: Instant
    because: WentBackBecause


class PlayerVersionView(Model):
    """One enrolled Node's version: what it boots next (`version`, None: no release is ready to boot),
    whether Central keeps one for it (`chosen`; False: the newest ready stable release), its version
    before the last change, an install's progress, and the release it last stated it runs (`running`,
    Central's record; None: not stated since it started). `went_back`: since a version was last chosen for it."""
    serial: Serial
    device_id: Identifier
    name: str                                  # what the Node is called (central/fleet/node_names.py)
    version: ReleaseTag | None
    chosen: bool
    previous: ReleaseTag | None
    install: InstallProgress | None
    running: Annotated[str, Field(max_length=128)] | None
    went_back: WentBackView | None


class ReleasesView(Model):
    """The Releases page: every observed release, every enrolled Node's version, and `default`, the
    release a Node with no version boots (the newest ready stable release; None: none is ready)."""
    read_at: Instant
    releases: tuple[ReleaseView, ...]
    players: tuple[PlayerVersionView, ...]
    default: ReleaseTag | None


class VersionChoice(Model):
    """The body of Update the wall and of Install: the release to put on."""
    version: ReleaseTag


__all__ = ["PlayerVersionView", "ReleaseView", "ReleasesView", "VersionChoice", "WentBackView"]
