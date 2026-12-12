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


def test_holding_names_the_pools_that_hold_each_photo_whatever_the_line_read(registry):
    """`PgSceneLines.holding` (Previous's photo is a slot's own only when its pool holds it): each
    named photo with the named pool keys whose in-pool rows hold it; a photo none of them holds, as
    another Source's, is left out. Mutation probe: answer every named photo -> the other Source's
    photo is held."""
    mine = [photo(f"m{index}", taken_at=1000.0 + index, width=3840, height=2160) for index in range(2)]
    other = [photo("o0", taken_at=1000.0, width=3840, height=2160)]
    seed_pool(registry, "library:1", mine)
    seed_pool(registry, "other:1", other)
    repository = MediaRepository(registry.db, registry.clock, times=ProcessTransactionClock(registry.clock))
    with registry.db.transaction() as conn:
        lines = repository.scene_lines_in(conn)
        (source,) = lines.sources({"library:1"}).values()
        assert lines.holding(frozenset({source.pool_key}), frozenset(
            {mine[1].asset_id, other[0].asset_id, "asset-unknown"})) == {
                mine[1].asset_id: frozenset({source.pool_key})}
