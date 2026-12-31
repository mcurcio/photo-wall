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
from central.infra.photo_library_store import PgPhotoLibrary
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


def test_a_line_read_deeper_is_ranked_once_and_reads_as_a_fresh_one_does(registry, monkeypatch):
    """The Planner reads a sparse line again at twice the depth, and ranking sorts the whole pool:
    one pass ranks the line once for its first reads, once more for a line deeper than that, and
    every read answers what a fresh `PgSceneLines` answers. Another line is ranked for itself.

    Mutation probe: answer a deeper read from what was ranked for a shallower one -> the deep read is
    short; hold the ranking whatever the query -> the second pass reads the first one's order."""
    pool = [photo(f"p{index}", taken_at=1000.0 + index, width=3840, height=2160) for index in range(300)]
    seed_pool(registry, "library:1", pool)
    repository = MediaRepository(registry.db, registry.clock, times=ProcessTransactionClock(registry.clock))
    ranked = []
    rank = PgPhotoLibrary.ranked_line_in
    monkeypatch.setattr(PgPhotoLibrary, "ranked_line_in",
                        staticmethod(lambda conn, query: ranked.append(query.limit) or rank(conn, query)))
    with registry.db.transaction() as conn:
        lines = repository.scene_lines_in(conn)
        (source,) = lines.sources({"library:1"}).values()
        query = LineQuery(pool_keys=(source.pool_key,), scene_id="wall", pass_number=1, order="shuffle",
                          now=registry.clock.utc(), limit=4, never=tuple(sorted((pool[7].asset_id, pool[9].asset_id))),
                          shape=ShapeBounds(classes=(ShapeClass(video=False, min_ratio=0.1, max_ratio=10),)))

        def read(over, limit, **changed):
            return over.line(query.model_copy(update={"limit": limit, **changed}))

        answers = {limit: read(lines, limit) for limit in (4, 8, 16, 32)}
        assert len(ranked) == 1
        answers |= {limit: read(lines, limit) for limit in (64, 128, 256, 512)}
        assert len(ranked) == 3      # past the first ranking, then past the second
        next_pass = read(lines, 32, pass_number=2)
        assert len(ranked) == 4
        for limit, answer in answers.items():
            assert answer == read(repository.scene_lines_in(conn), limit), limit
            assert len(answer.members) == min(limit, 298)
        assert next_pass == read(repository.scene_lines_in(conn), 32, pass_number=2)
        assert next_pass != answers[32]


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


def test_fitting_counts_each_photo_of_the_pools_that_the_shape_admits_once(registry):
    """What spare photos may come from (decision 0056), as `PoolLines.fitting` counts it: a photo two
    pools hold counts once, and the count stops at its limit. Mutation probe: count the pools' rows."""
    wide = [photo(f"w{index}", taken_at=1000.0 + index, width=3840, height=2160) for index in range(3)]
    tall = [photo("t0", taken_at=1000.0, width=2160, height=3840)]
    seed_pool(registry, "library:1", [*wide, *tall])
    seed_pool(registry, "other:1", wide[:2])
    repository = MediaRepository(registry.db, registry.clock, times=ProcessTransactionClock(registry.clock))
    shape = ShapeBounds(classes=(ShapeClass(video=False, min_ratio=1.5, max_ratio=2),))
    with registry.db.transaction() as conn:
        lines = repository.scene_lines_in(conn)
        keys = frozenset(source.pool_key for source in lines.sources({"library:1", "other:1"}).values())
        assert len(keys) == 2
        assert lines.fitting(keys, shape, limit=10) == 3
        assert lines.fitting(keys, shape, limit=2) == 2
