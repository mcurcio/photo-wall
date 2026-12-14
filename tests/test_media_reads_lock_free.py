"""An operator's read of the media takes no lock (docs/module-coordination.md, lock order).

The bench of 2026-12-13: a Save and apply now waited 5 s and was refused 503 lock_busy, and a Pi's
request at the same second too. Every Coordination holder that needs the media lock (the
scheduler's planning pass, a Pi's photo fetch) waited for it while holding Coordination, and the
media lock was held by operator reads across whole-pool work (the candidates of a Source: 1.8 s for
3000 photos). The media lock is for short writes alone: these reads answer at once while it is held.
Mutation probe: read `source_candidates` or `media_read` in `MediaRepository.transaction()` again
-> each waits out the lock and answers 503.
"""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from support.photo_pools import photo, seed_pool
from test_registry import ADMIN

from central.app import create_app
from central.db import MEDIA_LOCK

pytestmark = pytest.mark.db

READS = ("/v1/operator/media", "/v1/operator/sources/album:1/candidates")


@pytest.mark.parametrize("path", READS)
def test_an_operator_media_read_answers_while_the_media_lock_is_held(registry, path):
    seed_pool(registry, "album:1", [photo(f"album-{index}", taken_at=900 - index) for index in range(3)])
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    with TestClient(app, raise_server_exceptions=False) as client, ThreadPoolExecutor(max_workers=1) as workers:
        with registry.db.transaction() as holder:
            holder.execute("SELECT pg_advisory_xact_lock(%s)", (MEDIA_LOCK,))
            answer = workers.submit(client.get, path,
                                    headers={"Authorization": "Bearer " + ADMIN}).result(timeout=2)
    assert answer.status_code == 200, answer.text
