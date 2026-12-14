"""One pure Player state projection shared by REST and WebSocket transports."""

import hashlib
import json

from contracts.models import Plan


def project_state(delivery: dict) -> dict:
    """The state a negotiated session reads; its plan as `sent_plan` sends it."""
    return {
        "configuration": delivery["configuration"].model_dump(mode="json"),
        "plan": sent_plan(delivery["plan"]).model_dump(mode="json") if delivery["plan"] else None,
        "commits": [item.model_dump(mode="json") for item in delivery["commits"]],
        "revocations": [item.model_dump(mode="json") for item in delivery["revocations"]],
    }


def sent_plan(plan: Plan) -> Plan:
    """`plan` as its Player is sent it: without the spans a photo is on its way to
    (`UnfilledSpan.on_its_way`), which are Central's own record, read by Home alone. A Player refuses a
    whole state holding a field its release does not know (every Model is closed to unknown fields,
    and a Pi keeps its release until Install while Central moves at its deploy), and to every Player
    such a span is nothing wanted there, no trouble, as Home reads it; never a span no photo can be
    placed in, which it would call "no photo for this Frame". A new field inside the state goes to a
    Player only once it negotiated it (contracts/player_control.py CAPABILITIES)."""
    return plan.model_copy(update={"unfilled": tuple(span for span in plan.unfilled if not span.on_its_way)})


def state_digest(state: dict) -> str:
    """Bind an acknowledgment to what the state says: everything but the delivery's own name."""
    said = {key: value for key, value in state.items() if key not in ("delivery_id", "delivery_sequence")}
    encoded = json.dumps(said, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()
