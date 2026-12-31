-- Decision 0048: setting up a Frame by eye. What a person saw, the part under way, the short hold, and
-- each lamp's dimming found by eye. One repository writes and reads the first three
-- (central/infra/frame_setup_store.py); `lamp_dimming` is read beside `lamp_tables`
-- (central/infra/lamp_tables.py).
--
-- * `setup_matches`: append-only. One row is what a person saw (`seen`, central/frame_setup/model.py
--   `Seen`); a row is never edited, only withdrawn. Every value is worked out from the standing rows.
-- * `frame_setup_sittings`: the part under way at a Frame (one a Frame), with its lease, the drawing the
--   Frame shows and the lamps it asks for.
-- * `frame_holds`: "Just for now" at a Frame: the picture a little brighter, dimmer, warmer or cooler
--   until `until`.
-- * `lamp_dimming`: per room light, its light at a stated level as level ^ power, worked out from the
--   matches at every Frame. A measured table (`lamp_tables`) stands before it.
-- * `displays.panel_glass`: the share of the room's light the screen's surface throws back.
-- * Corrections stored so far were fitted to the curve the Player encoded with before this release, so
--   they are cleared, in the kept and sent history too (a Restore must not bring one back). A metered
--   setup finds its own again, so what it said it found (`display_found`) goes too.
-- * A measured setup's patches could not be recorded as sent: the list of test patterns had not grown
--   with contracts/tuning.py `TestPattern`. A setup by eye's own drawings are never recorded.
-- Plain statements, forward-only.
ALTER TABLE displays
    ADD COLUMN panel_glass DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (panel_glass BETWEEN 0 AND 0.05);
UPDATE displays SET correction = NULL WHERE correction IS NOT NULL;
UPDATE displays SET picture_session = picture_session #- '{draft,correction}'
WHERE picture_session->'draft'->'correction' IS NOT NULL;
DELETE FROM display_found WHERE part IN ('tone', 'colour');
UPDATE picture_history SET picture = picture - 'correction' WHERE picture ? 'correction';

ALTER TABLE picture_history DROP CONSTRAINT picture_history_check3, DROP CONSTRAINT picture_history_test_pattern_check;
ALTER TABLE picture_history ADD CONSTRAINT picture_history_entry_kind CHECK (
    (kind = 'kept' AND entry_kind IN ('kept-done', 'kept-copied', 'kept-set-up', 'kept-unrecorded'))
    OR (kind = 'sent' AND entry_kind IN ('sent-draft', 'sent-back', 'sent-kept')));
ALTER TABLE picture_history ADD CONSTRAINT picture_history_test_pattern_check CHECK (test_pattern IN (
    'white', 'grey-ramp', 'black-level', 'target-pre-software', 'target-post-software', 'patch-raw', 'patch'));
ALTER TABLE position_entries DROP CONSTRAINT position_entries_kind_check;
ALTER TABLE position_entries ADD CONSTRAINT position_entries_kind_check CHECK (kind IN (
    'kept-created', 'kept-saved', 'kept-set-up', 'kept-profile-changed', 'kept-turn-changed', 'kept-unrecorded',
    'sent-draft', 'sent-back'));

CREATE TABLE setup_matches (
    match_id      UUID PRIMARY KEY,
    frame_id      TEXT NOT NULL REFERENCES frames(id) ON DELETE CASCADE,
    display_id    UUID NOT NULL REFERENCES displays(id) ON DELETE CASCADE,
    sitting_id    UUID NULL,
    kind          TEXT NOT NULL,
    display_state INTEGER NOT NULL CHECK (display_state >= 0),
    seen          JSONB NOT NULL CHECK (jsonb_typeof(seen) = 'object'),
    at            DOUBLE PRECISION NOT NULL,
    created_by    TEXT NOT NULL,
    withdrawn_at  DOUBLE PRECISION NULL,
    withdrawn_by  TEXT NULL,
    CHECK ((withdrawn_at IS NULL) = (withdrawn_by IS NULL))
);
CREATE INDEX setup_matches_standing ON setup_matches (frame_id, display_id, at) WHERE withdrawn_at IS NULL;

CREATE TABLE frame_setup_sittings (
    frame_id     TEXT PRIMARY KEY REFERENCES frames(id) ON DELETE CASCADE,
    sitting_id   UUID NOT NULL UNIQUE,
    display_id   UUID NOT NULL REFERENCES displays(id) ON DELETE CASCADE,
    sitting      JSONB NOT NULL CHECK (jsonb_typeof(sitting) = 'object'),
    sequence     INTEGER NOT NULL CHECK (sequence >= 1),
    lease_until  DOUBLE PRECISION NOT NULL,
    drawing      JSONB NULL CHECK (jsonb_typeof(drawing) = 'array'),
    ask          BIGINT NOT NULL CHECK (ask >= 1),
    asked_at     DOUBLE PRECISION NOT NULL,
    lamp_asks    JSONB NULL CHECK (jsonb_typeof(lamp_asks) = 'array'),
    lamps_at     DOUBLE PRECISION NOT NULL,
    created_at   DOUBLE PRECISION NOT NULL,
    created_by   TEXT NOT NULL,
    changed_at   DOUBLE PRECISION NOT NULL,
    changed_by   TEXT NOT NULL
);

CREATE TABLE frame_holds (
    frame_id    TEXT PRIMARY KEY REFERENCES frames(id) ON DELETE CASCADE,
    brighter    INTEGER NOT NULL CHECK (brighter BETWEEN -2 AND 2),
    warmer      INTEGER NOT NULL CHECK (warmer BETWEEN -2 AND 2),
    until       DOUBLE PRECISION NOT NULL,
    created_at  DOUBLE PRECISION NOT NULL,
    created_by  TEXT NOT NULL,
    changed_at  DOUBLE PRECISION NOT NULL,
    changed_by  TEXT NOT NULL
);

CREATE TABLE lamp_dimming (
    light_id    TEXT PRIMARY KEY,
    power       DOUBLE PRECISION NOT NULL CHECK (power > 0),
    created_at  DOUBLE PRECISION NOT NULL,
    created_by  TEXT NOT NULL,
    changed_at  DOUBLE PRECISION NOT NULL,
    changed_by  TEXT NOT NULL
);
