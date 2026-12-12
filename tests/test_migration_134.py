"""134 (decision 0038, step 4) over rows seeded at the schema before it, in raw SQL as Central wrote
them (never through today's code): an HDMI port, a Frame's binding, a sent picture and a Position
trial go from the Player to its Node with nothing else about them changed, every Player gets its
Node's row, and each rebuilt constraint refuses what it names.

Mutation probes: skip the `devices` insert -> the demo Player's rows fail the migration; leave
`output_id` out of `picture_history_sent` -> the second port's equal change is refused.
"""
from __future__ import annotations

from uuid import UUID

import psycopg
import pytest
from support.migrations import migrate_before

from central.db import Database

pytestmark = pytest.mark.db

NODE, DEMO, RETIRED, PORTLESS = "node-a", "demo-b", "node-c", "node-d"     # device ids
PLAYERS = {NODE: "p-a", DEMO: "p-b", RETIRED: "p-c"}
PORTS = ("HDMI-A-1", "HDMI-A-2")
DISPLAY = UUID(int=134)
REKEYED = {"outputs": ("player_id", "output_id"), "frames": ("id",), "picture_history": ("id",),
           "frame_trials": ("trial_id",)}


def _seed(conn) -> None:
    for device, serial, retired in ((NODE, "aaaa", None), (RETIRED, "cccc", 50), (PORTLESS, "dddd", None)):
        conn.execute("INSERT INTO devices(device_id, serial, first_seen, last_seen, retired_at, generation, created_at, "
                     "created_by, changed_at, changed_by) VALUES (%s, %s, 1, 2, %s, 3, 1, 'node', 4, 'console')",
                     (device, serial, retired))
    for device, player in PLAYERS.items():
        conn.execute("INSERT INTO players(id, public_key, token_hash, registered_at, last_seen, retired_at, device_id, "
                     "authority_epoch, created_at, created_by, changed_at, changed_by) "
                     "VALUES (%s, %s, %s, 10, 60, %s, %s, 2, 11, 'console', 12, 'console')",
                     (player, f"key-{player}", f"hash-{player}", 50 if device == RETIRED else None, device))
    conn.execute("INSERT INTO displays(id, maker, product, name, serial, modes, matched_lux, panel_black, created_at, "
                 "created_by, changed_at, changed_by) VALUES (%s, 'ACM', 1, 'Screen', 'S1', '[]', 100, 0.2, 1, 'node', 1, "
                 "'node')", (DISPLAY,))
    for player in PLAYERS.values():
        for change, port in enumerate(PORTS, start=1):
            conn.execute("INSERT INTO outputs(player_id, output_id, observation, connected, display_report, "
                         "display_reported_at, display_id, document_change, document_digest, document, trial_change, "
                         "trial_digest, trial_document, created_at, created_by, changed_at, changed_by) "
                         "VALUES (%s, %s, '{\"connected\": true}', true, '{}', 20, %s, %s, 'd', '{}', 5, 't', '{}', "
                         "21, 'node', 22, 'central')", (player, port, DISPLAY, change))
    conn.execute("INSERT INTO walls(surface_id, name, created_at, created_by, changed_at, changed_by) "
                 "VALUES ('w-134', 'Wall', 1, 'console', 1, 'console')")
    for frame, player, port in (("bound", "p-a", "HDMI-A-1"), ("demo", "p-b", "HDMI-A-1"), ("free", None, None)):
        conn.execute("INSERT INTO frames(id, surface_id, x_mm, y_mm, calibration, name, lighting, generation, player_id, "
                     "output_id, configuration_revision, created_at, created_by, changed_at, changed_by) VALUES "
                     "(%s, 'w-134', 0, 0, '{}', %s, '{}', 3, %s, %s, 4, 30, 'console', 31, 'person:1')",
                     (frame, frame, player, port))
    conn.execute("INSERT INTO picture_history(id, kind, display_id, number, entry_kind, at, by, picture) "
                 "VALUES (gen_random_uuid(), 'kept', %s, 1, 'kept-done', now(), 'console', '{}')", (DISPLAY,))
    for player in ("p-a", "p-c"):
        for port in PORTS:         # the two ports' changes are numbered apart: both hold change 1
            conn.execute("INSERT INTO picture_history(id, kind, player_id, output_id, picture_change, display_id, "
                         "entry_kind, at, by, picture) VALUES (gen_random_uuid(), 'sent', %s, %s, 1, %s, 'sent-kept', "
                         "now(), 'central', '{}')", (player, port, DISPLAY))
    for generation, state in ((1, "saved"), (2, "active")):
        conn.execute("INSERT INTO frame_trials(trial_id, frame_id, generation, player_id, authority_epoch, output_id, "
                     "binding_generation, configuration_revision, calibration_revision, sequence, calibration, "
                     "candidate_sha256, state, created_at, touched_at, expires_at, hard_expires_at, lighting, created_by, "
                     "changed_at, changed_by) VALUES (%s, 'bound', %s, 'p-a', 2, 'HDMI-A-1', 3, 4, 1, 1, '{}', 'sha', %s, "
                     "40, 41, 42, 43, '{}', 'console', 44, 'console')", (UUID(int=generation), generation, state))


def _rows(conn, table: str) -> list[dict]:
    return [dict(row) for row in conn.execute(f"SELECT * FROM {table}").fetchall()]  # noqa: S608 (a name above)


def _by(rows, *key):
    return {tuple(row[each] for each in key): row for row in rows}


@pytest.fixture(scope="module")
def migrated(database_provisioner):
    """(the rows before, the rows after, the migrated database)."""
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "134")
            with db.transaction() as conn:
                _seed(conn)
                before = {table: _rows(conn, table) for table in (*REKEYED, "players", "devices")}
            migrate_before(db, "135")
            with db.transaction() as conn:
                after = {table: _rows(conn, table) for table in before}
            yield before, after, db
        finally:
            db.close()


@pytest.mark.parametrize("table", sorted(REKEYED))
def test_134_puts_every_row_under_its_node_and_changes_nothing_else(migrated, table):
    before, after, _ = migrated
    nodes = {player: device for device, player in PLAYERS.items()}
    expected = [{**{column: value for column, value in row.items() if column != "player_id"},
                 "device_id": nodes.get(row["player_id"])} for row in before[table]]
    key = ("device_id", "output_id") if table == "outputs" else REKEYED[table]
    assert len(after[table]) == len(before[table]) > 1
    assert _by(after[table], *key) == _by(expected, *key)


def test_134_gives_every_player_its_nodes_row(migrated):
    before, after, _ = migrated
    devices = _by(after["devices"], "device_id")
    assert {device for (device,) in devices} == {NODE, DEMO, RETIRED, PORTLESS}
    assert [devices[(row["device_id"],)] for row in before["devices"]] == before["devices"]
    demo = devices[(DEMO,)]
    assert demo.pop("changed_at") > 60
    assert demo == {"device_id": DEMO, "serial": None, "first_seen": 10, "last_seen": 60, "retired_at": None,
                    "generation": 1, "created_at": 11, "created_by": "console", "changed_by": "central",
                    **{column: None for column in ("deployment_id", "previous_deployment_id", "install",
                                                   "version_changed_at")}}
    assert after["players"] == before["players"]


_FRAME = ("INSERT INTO frames(id, surface_id, x_mm, y_mm, calibration, name, lighting, device_id, output_id, created_at, "
          "created_by, changed_at, changed_by) VALUES ('new', 'w-134', 0, 0, '{{}}', 'New', '{{}}', {binding}, 1, 'c', 1, 'c')")
_SENT = ("INSERT INTO picture_history(id, kind, device_id, output_id, picture_change, display_id, entry_kind, at, by, "
         "picture) VALUES (gen_random_uuid(), 'sent', {port}, '" + str(DISPLAY) + "', 'sent-kept', now(), 'c', '{{}}')")
_OUTPUT = ("INSERT INTO outputs(device_id, output_id, created_at, created_by, changed_at, changed_by) "
           "VALUES ({port}, 1, 'c', 1, 'c')")


@pytest.mark.parametrize(("constraint", "statement"), [
    ("players_node", "UPDATE players SET device_id='nowhere' WHERE id='p-a'"),
    ("outputs_pkey", _OUTPUT.format(port="'node-a', 'HDMI-A-1'")),
    ("outputs_node", _OUTPUT.format(port="'nowhere', 'HDMI-A-1'")),
    ("device_id", _OUTPUT.format(port="NULL, 'HDMI-A-1'")),
    ("frames_binding_both", _FRAME.format(binding="'node-a', NULL")),
    ("frames_binding_both", _FRAME.format(binding="NULL, 'HDMI-A-1'")),
    ("frames_binding_output", _FRAME.format(binding="'node-d', 'HDMI-A-1'")),
    ("frames_one_per_output", _FRAME.format(binding="'node-a', 'HDMI-A-1'")),
    ("picture_history_sent", _SENT.format(port="'node-a', 'HDMI-A-2', 1")),
    ("picture_history_sent_port", _SENT.format(port="NULL, 'HDMI-A-2', 1")),
    ("picture_history_node", _SENT.format(port="'nowhere', 'HDMI-A-2', 1")),
    ("frame_trials_node", "UPDATE frame_trials SET device_id='nowhere'"),
    ("device_id", "UPDATE frame_trials SET device_id=NULL"),
])
def test_134_every_constraint_refuses_what_it_names(migrated, constraint, statement):
    with pytest.raises(psycopg.IntegrityError) as refused, migrated[2].transaction() as conn:
        conn.execute(statement)
    assert constraint in (refused.value.diag.constraint_name, refused.value.diag.column_name)


def test_134_accepts_one_node_two_ports_and_the_same_change_on_each(migrated):
    """Bind the free Frame to a Node's second port, and send each port of a new Node its change 1."""
    with migrated[2].transaction() as conn:
        for port in PORTS:
            conn.execute(_OUTPUT.format(port=f"'node-d', '{port}'"))
            conn.execute(_SENT.format(port=f"'node-d', '{port}', 1"))
        conn.execute("UPDATE frames SET device_id='node-a', output_id='HDMI-A-2' WHERE id='free'")
