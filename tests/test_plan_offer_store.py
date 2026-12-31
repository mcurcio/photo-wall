"""Each stored plan offer is read and parsed once per process (central/infra/plan_offer_store.py), and
the table stays the one source of which offers there are and what they say.

Mutation probes: key what is held by the offer's revision alone -> the rewritten offer answers its old
plan; answer what is held without asking the table -> the deleted offer is still answered; never drop
what the table no longer holds -> the store grows with every offer there ever was.
"""
from __future__ import annotations

import pytest
from psycopg.types.json import Jsonb
from support.sql_statements import statements
from test_coordination import report, schedule, setup_players

from central.coordination import Coordinator
from central.infra.plan_offer_store import PlanOffers

pytestmark = pytest.mark.db


def documents(log: list[str]) -> int:
    """How many of the statements read an offer's document."""
    return sum("plan_offers" in statement and "manifest" in statement and statement.startswith("SELECT")
               for statement in log)


def _offered(registry):
    """A wall with one Player and an offer in the table."""
    players = setup_players(registry, 1)
    coordinator = Coordinator(registry.db, registry.clock)
    schedule(coordinator, ["frame-0"], starts=1000)
    return coordinator, players[0]


def test_an_offer_is_fetched_once_however_many_passes_and_deliveries_read_it(registry):
    coordinator, player = _offered(registry)
    coordinator.delivery(player["player_id"], 1)
    with statements() as log:
        for _ in range(3):
            assert coordinator.advance().failures == ()
            assert coordinator.delivery(player["player_id"], 1)["plan"] is not None
        assert coordinator.readiness(player["player_id"], report(coordinator, player))
    assert log and documents(log) == 0
    # Another process holds none yet: it fetches them for itself, once.
    other = Coordinator(registry.db, registry.clock)
    with statements() as log:
        first, again = (other.delivery(player["player_id"], 1)["plan"] for _ in range(2))
    assert documents(log) == 1
    assert first == again == coordinator.delivery(player["player_id"], 1)["plan"]


def test_an_offer_rewritten_or_deleted_in_the_table_is_never_answered_from_memory(registry):
    coordinator, player = _offered(registry)
    session, now = (player["player_id"], 1), registry.clock.utc()
    offers = PlanOffers()
    with registry.db.transaction() as conn:
        [stored] = offers.unexpired_in(conn, now)
        rewritten = stored.plan.model_copy(update={"layers": stored.plan.layers[:1]})
        assert rewritten != stored.plan
        conn.execute("UPDATE plan_offers SET manifest=%s", (Jsonb(rewritten.model_dump(mode="json")),))
        assert offers.latest_in(conn, *session).plan == rewritten
        conn.execute("UPDATE plan_offers SET manifest='{}'")
        assert offers.latest_in(conn, *session).plan is None      # it no longer reads: left out alone
        conn.execute("UPDATE plan_offers SET manifest=%s", (Jsonb(stored.plan.model_dump(mode="json")),))
        assert offers.current_in(conn, now)[0].plan == stored.plan
        assert offers.current_in(conn, stored.valid_until) == ()
        assert offers.expired_in(conn, stored.valid_until)[0].plan == stored.plan
        conn.execute("DELETE FROM execution_commits")
        conn.execute("DELETE FROM plan_offers")
        assert offers.latest_in(conn, *session) is None
        assert offers.named_in(conn, *session, stored.revision) is None
        assert offers.since_in(conn, *session, 0) == offers.up_to_in(conn, *session, 9, now) == ()


def test_the_store_holds_only_what_the_table_holds(registry):
    coordinator, player = _offered(registry)
    offers, held = PlanOffers(), []
    with registry.db.transaction() as conn:
        for revision in range(2, 12):
            conn.execute("INSERT INTO plan_offers SELECT (jsonb_populate_record(o, jsonb_build_object("
                         "'revision', %s::int))).* FROM plan_offers o WHERE revision=%s", (revision, revision - 1))
            conn.execute("DELETE FROM plan_offers WHERE revision<%s", (revision - 2,))
            offers.unexpired_in(conn, registry.clock.utc())
            held.append(len(offers))
    assert held == [2, 3, 3, 3, 3, 3, 3, 3, 3, 3]
