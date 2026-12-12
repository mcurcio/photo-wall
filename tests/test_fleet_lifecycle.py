"""A Node is retired in one place, `devices.retired_at`, and its Player with it (decision 0038, step 8):
its session ends, nothing it states is read, and it cannot enrol again.

Mutation probes: `ENROLLED_PLAYERS` without its retirement -> what is read of a retired Node; `retire`
raises no `authority_epoch` -> the first test; `FOR SHARE` with no `OF p` -> the two-connection test.
"""

import base64
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb
from support.devices import node_of, seed_device
from support.frames import frame_create
from support.trial_bus import draw
from test_registry import enroll

from central.content_catalog.catalog import device_id_for_serial
from central.fleet.device_fence import fence_in, retire_in
from central.infra.node_link_latest import latest_values_in
from central.infra.node_players import player_of_node_in
from central.infra.player_contact_store import opened_in, player_reports_in
from central.registry import (
    Enrollment,
    OutputReport,
    RegistryError,
    enrollment_message,
)
from contracts.node_state import FRAMES_KEY, PLAYER_LINE

SERIAL = "abcdef1234567890"
DEVICE_ID = device_id_for_serial(SERIAL)
assert DEVICE_ID is not None
PLAYER_ID = "p-lifecycle-test"
BOOT_ID = UUID(int=41)


def _seed_player(registry, *, offered: bool) -> None:
    """A Player on its Node's row, which a boot offer gave its serial (`offered`) or not."""
    with registry.db.transaction() as conn:
        seed_device(conn, DEVICE_ID, SERIAL if offered else None, at=900)
        conn.execute("INSERT INTO players(id,public_key,token_hash,registered_at,last_seen,"
                     "device_id,created_at,created_by,changed_at,changed_by) "
                     "VALUES(%s,%s,%s,900,900,%s,900,'node',900,'node')",
                     (PLAYER_ID, "test-public-key", "test-token-hash", DEVICE_ID))


def test_retiring_a_player_never_offered_retires_its_node_once(registry) -> None:
    _seed_player(registry, offered=False)
    registry.retire(node_of(registry, PLAYER_ID), by="console")
    registry.retire(node_of(registry, PLAYER_ID), by="console")
    with registry.db.transaction() as conn:
        device = conn.execute("SELECT retired_at,generation,created_by,changed_by FROM devices "
                              "WHERE device_id=%s", (DEVICE_ID,)).fetchone()
        player = conn.execute("SELECT authority_epoch FROM players WHERE id=%s", (PLAYER_ID,)).fetchone()
    assert device == {"retired_at": 1000, "generation": 2, "created_by": "node", "changed_by": "console"}
    assert player == {"authority_epoch": 2}
    assert [(each.id, each.retired_at) for each in registry.inventory().players] == [(PLAYER_ID, 1000)]


def test_retired_canonical_device_refuses_new_app_enrollment(registry) -> None:
    _seed_player(registry, offered=True)
    registry.retire(node_of(registry, PLAYER_ID), by="console")
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw().hex()
    nonce = registry.challenge(public)["nonce"]
    outputs = (OutputReport(output_id="HDMI-A-1", width_px=1920, height_px=1080),)
    boot_id = str(BOOT_ID)
    signature = base64.b64encode(key.sign(enrollment_message(
        nonce, outputs, DEVICE_ID, boot_id))).decode()
    request = Enrollment(public_key=public, nonce=nonce, outputs=outputs,
                         device_id=DEVICE_ID, boot_id=boot_id,
                         signature=signature)
    with pytest.raises(RegistryError, match="retired_device"):
        registry.enroll(request)


def test_a_bound_retirement_refusal_leaves_the_node_as_it_was(registry) -> None:
    _seed_player(registry, offered=False)
    with registry.db.transaction() as conn:
        conn.execute("INSERT INTO outputs(device_id,output_id,observation,created_at,created_by,changed_at,"
                     "changed_by) VALUES(%s,%s,%s,0,'node',0,'node')",
                     (DEVICE_ID, "HDMI-A-1", Jsonb({"output_id": "HDMI-A-1",
                                                    "width_px": 1920, "height_px": 1080})))
    registry.create_frame(frame_create("lifecycle-frame"), by="console")
    registry.bind("lifecycle-frame", node_of(registry, PLAYER_ID), "HDMI-A-1", expected_generation=0, by="console")
    with pytest.raises(RegistryError, match="node_bound"):
        registry.retire(node_of(registry, PLAYER_ID), by="console")
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT retired_at,generation FROM devices WHERE device_id=%s",
                            (DEVICE_ID,)).fetchone() == {"retired_at": None, "generation": 1}
        assert conn.execute("SELECT authority_epoch FROM players WHERE id=%s", (PLAYER_ID,)
                            ).fetchone()["authority_epoch"] == 1


def _read_of(registry, player: dict, epoch: int) -> dict:
    """What every reader of an enrolled Player says of it, asked on `epoch`."""
    installation, player_id = registry.installation, player["player_id"]
    with registry.db.transaction() as conn:
        stated = {of: len(latest_values_in(conn, PLAYER_LINE, FRAMES_KEY, of_players=of)) for of in (True, False)}
        return {
            "by token": installation.authenticate_in(conn, player["token"]) is not None,
            "sessions": [row["id"] for row in installation.active_sessions_in(conn)],
            "current": [installation.session_is_current_in(conn, player_id, epoch, lock=lock) for lock in (False, True)],
            "configured": installation.configuration_in(conn, player_id, epoch) is not None,
            "of its node": player_of_node_in(conn, DEVICE_ID),
            "heard": list(player_reports_in(conn, 1000).reports),
            "states": stated,
        }


def test_a_retired_nodes_player_is_refused_and_read_no_more(registry) -> None:
    """Asked on the epoch the retirement left, so only the retirement itself can refuse."""
    player, _, _ = enroll(registry, device_id=DEVICE_ID)
    draw(registry, DEVICE_ID)
    with registry.db.transaction() as conn:
        opened_in(conn, player["player_id"], 1, 1000)
    assert _read_of(registry, player, 1) == {
        "by token": True, "sessions": [player["player_id"]], "current": [True, True], "configured": True,
        "of its node": player["player_id"], "heard": [player["player_id"]], "states": {True: 1, False: 1}}
    assert registry.control_fact(player["player_id"]) is not None

    registry.retire(DEVICE_ID, by="console")
    with registry.db.transaction() as conn:      # as a contact of the epoch it left would be
        opened_in(conn, player["player_id"], 2, 1000)
        conn.execute("UPDATE players SET control_session=jsonb_set(control_session,'{authority_epoch}','2')")
    assert _read_of(registry, player, 2) == {
        "by token": False, "sessions": [], "current": [False, False], "configured": False,
        "of its node": None, "heard": [], "states": {True: 0, False: 0}}
    assert registry.control_fact(player["player_id"]) is None
    with pytest.raises(RegistryError, match="unauthorized") as refused:
        registry.authenticate(player["token"])
    assert refused.value.status == 401
    for epoch in (1, 2):
        for lock in (False, True):
            with registry.db.transaction() as conn, pytest.raises(RegistryError, match="stale_authority"):
                registry._control_player(conn, player["player_id"], epoch, lock=lock)


def test_a_session_at_work_and_a_retirement_never_wait_on_each_other_in_a_ring(registry) -> None:
    """A session's lock is its Player's row alone. The retirement writes the Node's row first, then the
    Player's, so a session that also locked the Node's row would wait on it while holding what it wants."""
    player, _, _ = enroll(registry, device_id=DEVICE_ID)
    player_id = player["player_id"]
    with registry.db.transaction() as retiring:
        retire_in(fence_in(retiring, DEVICE_ID, "change"), 1000, by="console")
        with registry.db.transaction() as session:
            session.execute("SET LOCAL lock_timeout='500ms'")
            assert registry.installation.session_is_current_in(session, player_id, 1, lock=True)
            registry._control_player(session, player_id, 1)
        retiring.execute("SET LOCAL lock_timeout='500ms'")
        retiring.execute("UPDATE players SET authority_epoch=authority_epoch+1 WHERE id=%s", (player_id,))
    with registry.db.transaction() as conn:
        assert not registry.installation.session_is_current_in(conn, player_id, 1, lock=True)


def test_a_session_call_that_waited_on_the_retirement_is_refused_by_its_epoch(registry) -> None:
    """The call's snapshot is from before the retirement; its Player's row is read anew after the wait."""
    player, _, _ = enroll(registry, device_id=DEVICE_ID)
    player_id = player["player_id"]

    def call() -> bool:
        with registry.db.transaction() as conn:
            return registry.installation.session_is_current_in(conn, player_id, 1, lock=True)

    with ThreadPoolExecutor(1) as pool:
        with registry.db.transaction() as holder:
            holder.execute("SELECT 1 FROM players WHERE id=%s FOR UPDATE", (player_id,))
            blocker = holder.info.backend_pid
            waiting = pool.submit(call)
            deadline = time.monotonic() + 5
            while not blocked_by(registry, blocker):
                assert not waiting.done() and time.monotonic() < deadline
                time.sleep(.02)
            retire_in(fence_in(holder, DEVICE_ID, "change"), 1000, by="console")
            holder.execute("UPDATE players SET authority_epoch=authority_epoch+1 WHERE id=%s", (player_id,))
        assert waiting.result(10) is False


def blocked_by(registry, pid: int) -> int:
    with registry.db.transaction() as probe:
        return probe.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
                             (pid,)).fetchone()["n"]
