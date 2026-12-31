"""One pure Player state projection shared by REST and WebSocket transports."""

import hashlib
import json
from collections.abc import Collection

from contracts.models import Plan
from contracts.player_control import RESTING_SHOWS, SCENE_PACE, SPARE_PHOTOS


def project_state(delivery: dict, reads: Collection[str]) -> dict:
    """The state a negotiated session reads; its plan as `sent_plan` sends it. `reads`: the
    capabilities (contracts/player_control.py CAPABILITIES) its Player offered."""
    return {
        "configuration": delivery["configuration"].model_dump(mode="json"),
        "plan": sent_plan(delivery["plan"], reads).model_dump(mode="json") if delivery["plan"] else None,
        "commits": [item.model_dump(mode="json") for item in delivery["commits"]],
        "revocations": [item.model_dump(mode="json") for item in delivery["revocations"]],
    }


def sent_plan(plan: Plan, reads: Collection[str]) -> Plan:
    """`plan` as its Player is sent it: without the spans a photo is on its way to
    (`UnfilledSpan.on_its_way`), which are Central's own record, read by Home alone. A Player refuses a
    whole state holding a field its release does not know (every Model is closed to unknown fields,
    and a Pi keeps its release until Install while Central moves at its deploy), and to every Player
    such a span is nothing wanted there, no trouble, as Home reads it; never a span no photo can be
    placed in, which it would call "no photo for this Frame". A new field inside the state goes only to
    a Player that offered to read it (contracts/player_control.py CAPABILITIES): one that does not know a
    Scene's pace (decision 0054) keeps the last picture of every video that ends early, and cut off from
    Central gives each photo the Scene's seconds."""
    sent = {"unfilled": tuple(span for span in plan.unfilled if not span.on_its_way)}
    if SCENE_PACE not in reads:
        sent |= {"layers": tuple(layer.model_copy(update={"ends_early": "hold_last"}) for layer in plan.layers),
                 "continuations": tuple(each.model_copy(update={"keeps_steps": False})
                                        for each in plan.continuations)}
    if SPARE_PHOTOS not in reads:       # decision 0056: it repeats the plan's own photos
        sent["continuations"] = tuple(each.model_copy(update={"spares": ()})
                                      for each in sent.get("continuations", plan.continuations))
    if RESTING_SHOWS not in reads:      # decision 0058: the Planner rests nothing on its Frames either
        sent["resting"] = ()
    elif SPARE_PHOTOS not in reads:
        sent["resting"] = tuple(each.model_copy(update={"spares": ()}) for each in plan.resting)
    return plan.model_copy(update=sent)


def state_digest(state: dict) -> str:
    """Bind an acknowledgment to what the state says: everything but the delivery's own name."""
    said = {key: value for key, value in state.items() if key not in ("delivery_id", "delivery_sequence")}
    encoded = json.dumps(said, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()
