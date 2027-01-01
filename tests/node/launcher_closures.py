"""Each Node launcher's first-party import closure over the source tree, under the packages its
program must never reach.

The launchers (appliance/launchers/<launcher>/__main__.py, installed by photo-wall-node) name
their entry module; the build holds each one's PATH to the package directories that entry's
imports reach (scripts/import_check.py, decision 0019). What a program must not reach inside those
directories (the broker never imports a host module, HostCore never the app lifecycle) is a
property of its closure, held here per launcher and judged by module_closure's refusal of a
forbidden module. Third-party imports are not judged here: the build's import check holds each
to its package's Depends (debian/control). Not a test module: the context tests import it.
"""
from __future__ import annotations

import tempfile
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final

from support.repo import REPO

from scripts import import_check
from scripts.module_closure import Closure, compute_closure, first_party_packages

_EVERY: Final = ("player", "central", "media", "gi")
FORBIDDEN: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType({
    "root-import": ("player", "central", "gi", "appliance.host", "appliance.apps.broker",
                    "appliance.apps.broker_runner", "appliance.apps.process_linux"),
    "node-bootstrap": (*_EVERY, "appliance.host", "appliance.health", "appliance.display_host"),
    "display-controller": _EVERY,
    # The root step before Weston starts: the connector and the request, never the controller.
    "display-signal-range": (*_EVERY, "appliance.display_host.runner", "appliance.display_host.picture",
                             "appliance.display_host.weston", "nodeapi"),
    # HostCore speaks only on the bus (decision 0034, S4c): no app lifecycle or boot stage.
    "host-core": (*_EVERY, "appliance.apps", "appliance.display_host", "appliance.health",
                  "appliance.boot"),
    "app-broker": (*_EVERY, "appliance.host"),
    # The log reader: the journal and the bus, nothing of the Node's own.
    "log-reader": (*_EVERY, "appliance.host", "appliance.apps", "appliance.display_host", "appliance.health",
                   "appliance.boot", "appliance.kernel"),
    # Content (decision 0063) finds this Pi's own photos with the library's client and Central's pure rules,
    # never Central's stores nor the worker, and reaches no other context.
    "node-content": ("player", "gi", "cv2", "central.infra", "central.db", "central.app", "central.fleet",
                     "central.planner", "media.worker", "media.prepare",
                     "nodeapi.hub", "appliance.host", "appliance.health", "appliance.display_host",
                     "appliance.apps", "appliance.boot", "appliance.kernel"),
    # This Pi's media work (decision 0069): the library's client and the work, nothing of a queue's making or the bus.
    "node-media": ("player", "gi", "cv2", "pillow_heif", "central.infra", "central.db", "central.app", "central.fleet",
                   "central.planner", "media.worker", "media.prepare", "nodeapi", "nats", "appliance.content.content",
                   "appliance.content.choosing", "appliance.content.making", "appliance.host", "appliance.health",
                   "appliance.display_host", "appliance.apps", "appliance.boot"),
    # The card's chooser reads the two node feeds alone: no bus (decision 0038, step 5).
    "health-judge": (*_EVERY, "nodeapi", "nats"),
    # The page only reads (decision 0055): never the sessions that write, nor another context's code.
    "node-page": (*_EVERY, "nodeapi.node", "nodeapi.hub", "appliance.host", "appliance.health",
                  "appliance.display_host", "appliance.apps", "appliance.boot"),
})


def entries() -> Mapping[str, str]:
    """launcher -> ENTRY, read from the source tree's launchers as the build reads them."""
    with tempfile.TemporaryDirectory(prefix="launchers-") as temporary:
        root = Path(temporary) / import_check.COMPOSITION / "usr/lib/photo-wall"
        root.mkdir(parents=True)
        (root / "node").symlink_to(REPO / "appliance/launchers")
        return {name: entry for name, (entry, _path) in
                import_check.launchers(Path(temporary)).items()}


def closure(launcher: str) -> Closure:
    """The launcher's entry closure; ClosureError when it reaches a forbidden module."""
    return compute_closure((entries()[launcher],), repo=REPO,
                           first_party=first_party_packages(REPO),
                           forbidden=FORBIDDEN[launcher], third_party=None)
