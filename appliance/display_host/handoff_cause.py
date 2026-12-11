"""Why Display hands a connected Output to no run: the handoff's own vocabulary
(appliance/display_host/handoff.py `not_handed_off` decides it), which the HDMI port states as its
reason (appliance/display_host/layer_states.py). Stdlib only, so that pure rule takes no compositor
code."""
from __future__ import annotations

from enum import StrEnum


class NotHandedOff(StrEnum):
    """Why a connected Output is handed to no run."""

    NO_FRAME = "no_frame"   # its Output document binds no Frame (or none came)
    NO_RUN = "no_run"       # the app broker has told Display no current run


__all__ = ["NotHandedOff"]
