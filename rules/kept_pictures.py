"""Which picture a port shows, pure (decision 0060): a Pi keeps each display's picture and "Just for now"
itself, and Central's picture document adds only what is passing. Central and the Pi read one `held`, so what
the Pi shows is what Central's pages show.

Rules this module owns (one home each):
- **What a display keeps, on a port** (`kept_for`): the picture kept for the display that is there, found by
  what its EDID says it is, on whichever port it is now. Two displays that say the same are told apart by port.
- **What a port shows** (`shown_on`): while a change is being tried there, the document. Otherwise the
  display's kept picture under its hold, whatever the document says of it, with the document's test pattern
  and the hardware codes it puts back (those the kept picture does not set). With nothing kept, the document.
- **How long a change is tried without a word from Central** (TRYING_SECONDS): Central raises `trying`
  every TRYING_SAID_SECONDS while the person is at it, so a Pi that lost Central goes back by itself.
- **"Just for now"** (`held`): a step brighter takes a quarter stop off the light full white stands for, a step
  warmer HOLD_KELVIN off the colour temperature, each kept in its range.
- **The same pictures** (`same_pictures`): what is being tried, and holds that have ended, aside.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Final

from contracts.node_kept_pictures import DisplayPicture, Hold, KeptPicture, KeptPictures
from contracts.node_output import DisplayIdentity
from contracts.node_picture import (
    KELVIN_MAX,
    KELVIN_MIN,
    MATCHED_LUX_MAX,
    MATCHED_LUX_MIN,
    PICTURE_LIST,
    PictureDocument,
    VcpCode,
)

HOLD_LIGHT: Final = 2 ** 0.25             # one step of "Just for now": a quarter stop
HOLD_KELVIN: Final = 500
TRYING_SAID_SECONDS: Final = 60           # Central says again that a change is still being tried this often
TRYING_SECONDS: Final = 180.0             # the Pi's bound, on its own clock: past the longest gap between two


def held(picture: DisplayPicture, hold: Hold | None, now: float) -> DisplayPicture:
    """`picture` under `hold` (the module's rule). Unchanged with no hold, or once it ended."""
    if hold is None or hold.until <= now:
        return picture
    lux = min(MATCHED_LUX_MAX, max(MATCHED_LUX_MIN, picture.light.matched_lux / HOLD_LIGHT ** hold.brighter))
    kelvin = min(KELVIN_MAX, max(KELVIN_MIN, picture.software.colour_temperature_kelvin - HOLD_KELVIN * hold.warmer))
    return replace(picture, light=replace(picture.light, matched_lux=lux),
                   software=replace(picture.software, colour_temperature_kelvin=kelvin))


def kept_for(pictures: KeptPictures | None, output_id: str, display: DisplayIdentity | None) -> KeptPicture | None:
    """What is kept for `display`, on `output_id` now; None for a display nothing is kept for."""
    if pictures is None or display is None:
        return None
    alike = [kept for kept in pictures.displays if kept.display == display]
    here = [kept for kept in alike if kept.output_id == output_id]
    return next(iter(here or alike), None)


def shown_on(document: PictureDocument, kept: KeptPicture | None, *, trying: bool, now: float | None,
             put_back: Mapping[VcpCode, int] | None = None) -> PictureDocument:
    """What `document`'s port shows, as a document of the same change (the module's rule). `kept`: what is kept
    for the display there. `trying`: whether a change is still being tried. `now`: the wall clock, None while it
    is not known to be right, when a hold is Central's to end. `put_back`: the codes the Pi puts back itself, in
    place of the document's, once it gave up on what the document was trying."""
    if kept is None:
        return document
    here = kept.output_id == document.output_id          # else the document is about the display that was there
    if here and (trying or (kept.hold is not None and now is None and put_back is None)):
        return document
    picture = held(kept.picture, kept.hold, now or 0.0)
    back = put_back if put_back is not None else document.hardware if here else {}
    hardware = {**back, **picture.hardware}
    return replace(document, hardware={code: hardware[code] for code in PICTURE_LIST if code in hardware},
                   software=picture.software, signal_range=picture.signal_range, light=picture.light,
                   correction=picture.correction)


def same_pictures(one: KeptPictures, other: KeptPictures, now: float) -> bool:
    """Whether the two keep the same from `now` on (the module's rule)."""
    return _lasting(one, now) == _lasting(other, now)


def _lasting(pictures: KeptPictures, now: float) -> tuple[KeptPicture, ...]:
    return tuple(replace(kept, trying=None, hold=None if kept.hold is None or kept.hold.until <= now else kept.hold)
                 for kept in pictures.displays)


__all__ = ["HOLD_KELVIN", "HOLD_LIGHT", "TRYING_SAID_SECONDS", "TRYING_SECONDS", "held", "kept_for", "same_pictures", "shown_on"]
