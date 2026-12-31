"""A Display's picture history, pure (configuration snapshots; owner, 2026-10-13: "configuration
snapshots" that keep "a history of what has been done in the past"; migration 096).

Two kinds of entry, each written where its state converges and never by an editor:

- **Kept** entries, keyed by Display: what Photo Wall keeps, appended by the one kept write
  (central/infra/display_store.py `write_picture`: Done and Copy), numbered per Display in commit
  order under the Display's row lock. A kept write that finds the stored values differ from the
  Display's newest kept entry first appends an unrecorded one (`unrecorded_record`, design rule 3),
  so nothing changes unseen.
- **Sent** entries, keyed by port: what Central sent the Pi, appended by the picture document's
  projection (`output_documents`) each time the port's `picture_change` rises (its number), with the
  Display seen there and the Frame bound to it then (`sent_record` decides the kind).

An entry is a record of what was, never a second source of current state: the stored picture
(displays) and the picture document (outputs.picture_document) stay the truth. Every `at` is PostgreSQL's
clock at the append. The Picture tab's Restore is a session edit and lives with the session's rules
(central/displays/picture.py `restored`); a test pattern is never restored.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final
from uuid import UUID

from central.displays.picture import PictureSession, default_picture
from contracts.node_kept_pictures import DisplayPicture
from contracts.node_picture import TestPatternAsk
from contracts.tuning import TestPattern


class PictureEntryKind(StrEnum):
    """Why an entry was written (the stored `kind`)."""
    KEPT_DONE = "kept-done"                 # Done kept a session's draft
    KEPT_COPIED = "kept-copied"             # Copy wrote another Display's values here
    KEPT_SET_UP = "kept-set-up"             # the setup by eye worked these values out (decision 0048)
    KEPT_UNRECORDED = "kept-unrecorded"     # the stored values differed from the newest kept entry when a
                                            # kept write came: changed outside Photo Wall at an unknown
                                            # time before `at` (a migration, a repair)
    SENT_DRAFT = "sent-draft"               # an open session's draft (and test pattern): not kept
    SENT_BACK = "sent-back"                 # Revert or a lapse put the wall back from a draft; nothing kept
    SENT_KEPT = "sent-kept"                 # the kept values sent anew (after Done, Copy, a Display newly seen)


KEPT_KINDS: Final = frozenset({PictureEntryKind.KEPT_DONE, PictureEntryKind.KEPT_COPIED,
                               PictureEntryKind.KEPT_SET_UP, PictureEntryKind.KEPT_UNRECORDED})
SENT_KINDS: Final = frozenset({PictureEntryKind.SENT_DRAFT, PictureEntryKind.SENT_BACK,
                               PictureEntryKind.SENT_KEPT})


@dataclass(frozen=True)
class Port:
    """One HDMI port of one Node: a sent entry's key."""
    device_id: str
    output_id: str


@dataclass(frozen=True)
class PictureRecord:
    """What a writer appends; the store gives it its id, number and time. `test_pattern` is a sent
    kind's only (None for every kept kind); `restored_from` the entry the session's draft was last
    restored from; `light_recorded` False only for an entry read back from before the Display's light
    (decision 0028, migration 099): its `picture.light` is then a stand-in, never a value it
    recorded."""
    kind: PictureEntryKind
    picture: DisplayPicture
    session_id: UUID | None
    restored_from: UUID | None
    test_pattern: TestPattern | None
    light_recorded: bool = True


@dataclass(frozen=True)
class PictureEntry:
    """One stored entry. `number`: a kept entry's commit order per Display, a sent entry's port
    `picture_change`; `at`: aware UTC, PostgreSQL's clock_timestamp() at the append; `port` and
    `frame_id` (the Frame bound to the port then, None when unbound or since deleted): sent kinds
    only."""
    entry_id: UUID
    display_id: UUID
    number: int
    at: datetime
    port: Port | None
    frame_id: str | None
    record: PictureRecord


def same_values(a: DisplayPicture, b: DisplayPicture, *, light_known: bool = True) -> bool:
    """`a` and `b` set the same picture: equal hardware, software, signal range and, when
    `light_known` (False: one of them is an entry from before the Display's light), light."""
    return (dict(a.hardware) == dict(b.hardware) and a.signal_range == b.signal_range
            and a.software == b.software and (not light_known or a.light == b.light))


def unrecorded_record(latest_kept: PictureEntry | None, stored: DisplayPicture) -> PictureRecord | None:
    """Design rule 3, before a kept write: a KEPT_UNRECORDED record of `stored` (no session, no
    restore, no test pattern) when it differs (`same_values`) from the newest kept entry's picture,
    or when the Display has no kept entry and `stored` is not `picture.default_picture()`; else
    None (nothing changed unseen)."""
    if latest_kept is None:
        changed = not same_values(stored, default_picture())
    else:
        changed = not same_values(latest_kept.record.picture, stored, light_known=latest_kept.record.light_recorded)
    return PictureRecord(PictureEntryKind.KEPT_UNRECORDED, stored, None, None, None) if changed else None


def done_record(session: PictureSession) -> PictureRecord:
    """The KEPT_DONE record of `session`'s draft: its session id and `restored_from`."""
    return PictureRecord(PictureEntryKind.KEPT_DONE, session.draft, session.session_id, session.restored_from, None)


def copied_record(picture: DisplayPicture) -> PictureRecord:
    """The KEPT_COPIED record of the values Copy wrote on a target Display (no session)."""
    return PictureRecord(PictureEntryKind.KEPT_COPIED, picture, None, None, None)


def set_up_record(picture: DisplayPicture) -> PictureRecord:
    """The KEPT_SET_UP record of the values the setup by eye worked out (decision 0048)."""
    return PictureRecord(PictureEntryKind.KEPT_SET_UP, picture, None, None, None)


def sent_record(*, session: PictureSession | None, now: float, previous: PictureEntry | None,
                picture: DisplayPicture, test_pattern: TestPatternAsk | None, display_id: UUID) -> PictureRecord:
    """The sent record of a picture document whose picture_change rose at Central's `now` for Display
    `display_id` (the one seen on the port), carrying `picture` (the values in force with any pending
    put-back, as the document) and the ask's pattern:
    - SENT_DRAFT while `session` is live at `now` (its session id and `restored_from`);
    - else SENT_BACK when `previous` (the port's newest sent entry) is the same Display's SENT_DRAFT
      and its picture differs from `picture` (`same_values`): the draft went and the wall was put
      back (previous's session id, no restore); another Display's draft (a panel swap) put nothing
      of this Display's back;
    - else SENT_KEPT (no session, no restore).
    ValueError("sent_test_pattern") for a test pattern with no live session (the projection never
    sends one)."""
    if session is not None and session.lease.live(now):
        return PictureRecord(PictureEntryKind.SENT_DRAFT, picture, session.session_id, session.restored_from,
                             None if test_pattern is None else test_pattern.pattern)
    if test_pattern is not None:
        raise ValueError("sent_test_pattern")
    if (previous is not None and previous.display_id == display_id
            and previous.record.kind is PictureEntryKind.SENT_DRAFT
            and not same_values(previous.record.picture, picture, light_known=previous.record.light_recorded)):
        return PictureRecord(PictureEntryKind.SENT_BACK, picture, previous.record.session_id, None, None)
    return PictureRecord(PictureEntryKind.SENT_KEPT, picture, None, None, None)


__all__ = ["KEPT_KINDS", "SENT_KINDS", "PictureEntry", "PictureEntryKind", "PictureRecord", "Port",
           "copied_record", "done_record", "same_values", "sent_record", "set_up_record", "unrecorded_record"]
