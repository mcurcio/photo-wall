"""A read takes no lock (docs/module-coordination.md, lock order): every read of the media
repository, and every operator read route, answers while Central's locks are held.

The bench of 2026-12-13: a Save and apply now waited 5 s and was refused 503 lock_busy, and a Pi's
request at the same second too. Every Coordination holder that needs the media lock (the
scheduler's planning pass, a Pi's photo fetch) waited for it while holding Coordination, and the
media lock was held by operator reads across whole-pool work (the candidates of a Source: 1.8 s for
3000 photos). The media lock is for writers alone.

Held as a class, not per route: every method of `MediaRepository` that opens its own transaction is
named here as a read or a write (a new one fails `test_every_media_repository_method_is_a_read_or_a_write`
until it is), and every read is called while the locks are held; every parameterless operator GET
route the app mounts is requested the same way, so a new read route is covered as it lands.
Mutation probes: read `source_candidates`, `author_authored_candidates`, `health` or `media_read`
in `MediaRepository.transaction()` again -> that read waits out the lock and fails here.
"""
import inspect
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from support.photo_pools import photo, seed_pool
from test_registry import ADMIN

from central.app import create_app
from central.db import ProcessTransactionClock
from central.lock_waits import CENTRAL_LOCKS
from central.media_repository import MediaRepository
from central.wall_plan.fit_settings import FitSettings

pytestmark = pytest.mark.db

ANSWERS_WITHIN = 2       # seconds: a read that waits on a lock waits out the 5 s lock timeout
ALBUM = tuple(photo(f"album-{index}", taken_at=900 - index) for index in range(3))

# Each MediaRepository method that opens its own transaction, as what it does. The reads are called
# below with the arguments beside them.
READS = {
    "sources": (),
    "source_candidates": ("album:1",),
    "author_authored_candidates": ("album:1", (ALBUM[0].asset_id,)),
    "variant_inputs": ("asset-" + "0" * 64 + "." + "1" * 64,),
    "health": (),
    "worker_running": (),
    "media_read": (),
}
WRITES = {"transaction", "worker_status", "request_measurements"}

# Requested over HTTP: the media's routes that take a parameter or a body, each answering 200.
MEDIA_ROUTES = (("GET", "/v1/operator/sources/album:1/candidates", None),
                ("POST", "/v1/operator/authored-candidates",
                 {"source_ref": "album:1", "asset_ids": [ALBUM[0].asset_id]}))
# A stream answers for as long as it is open (decision 0039): not a read that ends.
STREAMS = {"/v1/operator/home/changes"}


@contextmanager
def _locks_held(registry):
    """Every lock of Central's (`CENTRAL_LOCKS`: Coordination, Runtime, the media lock) held by one
    open transaction, as a planning pass or a writer holds them."""
    with registry.db.transaction() as holder:
        for lock in CENTRAL_LOCKS:
            holder.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
        yield


def _own_transaction_methods() -> set[str]:
    """The public methods of MediaRepository that take no caller's connection: each opens its own."""
    return {name for name, member in vars(MediaRepository).items()
            if not name.startswith("_") and callable(getattr(MediaRepository, name))
            and "conn" not in inspect.signature(getattr(MediaRepository, name)).parameters}


def test_every_media_repository_method_is_a_read_or_a_write():
    assert _own_transaction_methods() == set(READS) | WRITES


@pytest.mark.parametrize("method", sorted(READS))
def test_a_media_repository_read_answers_while_centrals_locks_are_held(registry, method):
    seed_pool(registry, "album:1", ALBUM)
    repository = MediaRepository(registry.db, registry.clock,
                                 times=ProcessTransactionClock(registry.clock))
    call = getattr(repository, method)
    kwargs = {"settings": FitSettings()} if method == "source_candidates" else {}
    with ThreadPoolExecutor(max_workers=1) as workers, _locks_held(registry):
        workers.submit(call, *READS[method], **kwargs).result(timeout=ANSWERS_WITHIN)


def _read_routes(app) -> list[tuple[str, str, dict | None]]:
    gets = sorted(route.path for route in app.routes
                  if isinstance(route, APIRoute) and "GET" in route.methods
                  and route.path.startswith("/v1/operator/") and "{" not in route.path
                  and route.path not in STREAMS)
    return [("GET", path, None) for path in gets] + list(MEDIA_ROUTES)


def test_every_operator_read_route_answers_while_centrals_locks_are_held(registry):
    seed_pool(registry, "album:1", ALBUM)
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    headers = {"Authorization": "Bearer " + ADMIN}
    routes = _read_routes(app)
    assert len(routes) > 20, routes          # the sweep found the routes, not an empty list
    refused = []
    with (TestClient(app, raise_server_exceptions=False) as client,
          ThreadPoolExecutor(max_workers=1) as workers, _locks_held(registry)):
        for method, path, body in routes:
            answer = workers.submit(client.request, method, path, headers=headers,
                                    json=body).result(timeout=ANSWERS_WITHIN)
            if answer.status_code >= 500 or ((method, path, body) in MEDIA_ROUTES
                                             and answer.status_code != 200):
                refused.append((method, path, answer.status_code, answer.text[:200]))
    assert refused == []
