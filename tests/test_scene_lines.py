"""A Scene's line over PostgreSQL (central/media_repository.py `PgSceneLines`) leaves the Never show
list out before it takes the top `limit` (decision 0036, As built: slice 3): a listed photo neither
comes back nor takes a place a photo the Scene may show would have had.

Mutation probe: keep the listed members in `PgSceneLines.line` -> the listed photo is in the line and
the last photo is pushed out.
"""
from __future__ import annotations

import pytest
from support.photo_pools import photo, seed_pool

from central.db import ProcessTransactionClock
from central.media_repository import MediaRepository
from central.wall_plan.order import LineQuery, ShapeBounds, ShapeClass

pytestmark = pytest.mark.db


def test_the_line_leaves_the_never_list_out_before_its_limit(registry):
    pool = [photo(f"p{index}", taken_at=1000.0 + index, width=3840, height=2160) for index in range(3)]
    seed_pool(registry, "library:1", pool)
    repository = MediaRepository(registry.db, registry.clock, times=ProcessTransactionClock(registry.clock))
    with registry.db.transaction() as conn:
        lines = repository.scene_lines_in(conn)
        (source,) = lines.sources({"library:1"}).values()
        query = LineQuery(pool_keys=(source.pool_key,), scene_id="wall", pass_number=1, order="chronological",
                          now=registry.clock.utc(), limit=2,
                          shape=ShapeBounds(classes=(ShapeClass(video=False, min_ratio=0.1, max_ratio=10),)))
        assert [member.candidate.asset_id for member in lines.line(query).members] == [
            pool[0].asset_id, pool[1].asset_id]
        listed = query.model_copy(update={"never": (pool[0].asset_id,)})
        assert [member.candidate.asset_id for member in lines.line(listed).members] == [
            pool[1].asset_id, pool[2].asset_id]
