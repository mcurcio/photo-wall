"""Whether a Node runs well on the version chosen for it (decision 0053). PURE: from the Node's layers as
Central reads them, never from its Frames (photos, a cable or a Display can darken those on any version).

A version is judged only by what a Node says while it states that it is on it. A Node that is not heard
is judged by nobody here: its next boot request decides (central/infra/player_versions.py
`boot_deployment_in`)."""
from __future__ import annotations

from enum import StrEnum
from typing import Final, Literal

from central.content_catalog.boot_policy import WentBackBecause
from central.fleet.node_layers import NodeLayersView
from contracts.layers import PlayerNote, PlayerWord

WELL_SECONDS: Final = 60.0              # its Player runs this long without a break: it runs well
DOWN_SECONDS: Final = 180.0             # its Player is down this long: it did not come up
# Longer than the Node itself allows a start (photo-wall-node-prepare.service, TimeoutStartSec=1200):
# a slow download is never cut short.
STARTING_SECONDS: Final = 1800.0
TRIES: Final = 2                        # starts that never ran well before the next one goes back


class Standing(StrEnum):
    """How the Node stands on its chosen version now. NOT_JUDGED: it is not heard, not on it yet, or being
    restarted on somebody's word."""
    WELL = "well"
    STARTING = "starting"
    PLAYER_DOWN = "player_down"
    CANNOT_DRAW = "cannot_draw"
    NOT_JUDGED = "not_judged"


def standing(layers: NodeLayersView, version: str, *, under_way: bool) -> Standing:
    """`version`: the chosen version as the Node would state it. `under_way`: a reboot, a restart or an
    Install is taking it down for a limited time."""
    node, player = layers.node, layers.player
    if node.reach != "online" or under_way:
        return Standing.NOT_JUDGED
    if node.version != version:      # None too: it says nothing of itself, so nothing is known of it
        return Standing.NOT_JUDGED
    if player.state is PlayerWord.STARTING_UP:
        return Standing.STARTING
    if player.state is not PlayerWord.RUNNING:       # CANT_TELL too: what starts the Player has stopped
        return Standing.PLAYER_DOWN
    return Standing.CANNOT_DRAW if PlayerNote.CANNOT_DRAW in player.notes else Standing.WELL


def verdict(now: Standing, seconds: float) -> Literal["proven"] | WentBackBecause | None:
    """What follows once the Node has stood like this for `seconds` without a break; None: nothing yet."""
    if now is Standing.WELL:
        return "proven" if seconds >= WELL_SECONDS else None
    if now is Standing.STARTING:
        return "start_unfinished" if seconds >= STARTING_SECONDS else None
    if now is Standing.PLAYER_DOWN:
        return "player_down" if seconds >= DOWN_SECONDS else None
    if now is Standing.CANNOT_DRAW:
        return "cannot_draw" if seconds >= DOWN_SECONDS else None
    return None


__all__ = ["DOWN_SECONDS", "STARTING_SECONDS", "TRIES", "WELL_SECONDS", "Standing",
           "WentBackBecause", "standing", "verdict"]
