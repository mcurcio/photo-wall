"""Player retirement advances the device lifecycle and refuses re-enrollment of a retired device."""

import base64
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb
from support.devices import node_of, seed_device
from support.frames import frame_create

from central.content_catalog.catalog import device_id_for_serial
from central.registry import (
    Enrollment,
    OutputReport,
    RegistryError,
    enrollment_message,
)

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
        player = conn.execute("SELECT retired_at,authority_epoch FROM players WHERE id=%s",
                              (PLAYER_ID,)).fetchone()
    assert device == {"retired_at": 1000, "generation": 2, "created_by": "node", "changed_by": "console"}
    assert player == {"retired_at": 1000, "authority_epoch": 2}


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
        assert conn.execute("SELECT retired_at FROM players WHERE id=%s", (PLAYER_ID,)
                            ).fetchone()["retired_at"] is None
