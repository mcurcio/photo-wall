"""Equipment-serial identity derivation, shared by Central's node records
(central/content_catalog/catalog.py device_id_for_serial) and the Player
(player/service.py hardware_boot_context) so a given Pi resolves to the SAME
`device_id` (0008: device_id is the immutable serial).
"""

import hashlib
import re

MAX_RAW_BYTES = 256
# A raw-serial read site reads exactly READ_CAP bytes so an oversized file is
# detected (raw longer than MAX_RAW_BYTES survives normalization) rather than
# silently truncated to something that validates.
READ_CAP = MAX_RAW_BYTES + 1
_NORMALIZED_PATTERN = re.compile(rb"[a-z0-9-]+")


def normalized_serial(raw: bytes) -> str | None:
    """The serial as every side writes it: `raw` without the NUL and line ends around it, lower case.
    None when that is empty, oversized or outside `[a-z0-9-]`, so a caller can try the next equipment
    source in its own precedence list instead of trusting untrusted bytes."""
    normalized = raw.strip(b"\x00\r\n ").lower()
    if not normalized or len(normalized) > MAX_RAW_BYTES or not _NORMALIZED_PATTERN.fullmatch(normalized):
        return None
    return normalized.decode()


def equipment_device_id(kind: str, raw: bytes) -> str | None:
    """The `device-<64hex>` form of a raw hardware identifier, used for `device_id` everywhere:
    the hash of its `normalized_serial`, None where that refuses it."""
    serial = normalized_serial(raw)
    return None if serial is None else "device-" + hashlib.sha256(f"{kind}:{serial}".encode()).hexdigest()
