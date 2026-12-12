"""One pure Player state projection shared by REST and WebSocket transports."""

import hashlib
import json


def project_state(delivery: dict) -> dict:
    """The state a negotiated session reads."""
    return {
        "configuration": delivery["configuration"].model_dump(mode="json"),
        "plan": delivery["plan"].model_dump(mode="json") if delivery["plan"] else None,
        "commits": [item.model_dump(mode="json") for item in delivery["commits"]],
        "revocations": [item.model_dump(mode="json") for item in delivery["revocations"]],
    }


def state_digest(state: dict) -> str:
    """Bind an acknowledgment to what the state says: everything but the delivery's own name."""
    said = {key: value for key, value in state.items() if key not in ("delivery_id", "delivery_sequence")}
    encoded = json.dumps(said, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()
