-- Decision 0048, amended: a card match starts again when a lamp changes under it, unless this Frame was set to
-- carry on all the same. One row a Frame, none until somebody chose.
-- A tool open while Central was replaced is stored in the shape before this one, so it ends; every match it kept
-- stays (setup_matches is not touched). Plain statements, forward-only.
CREATE TABLE frame_setup_choices (
    frame_id        TEXT PRIMARY KEY REFERENCES frames(id) ON DELETE CASCADE,
    light_changes   TEXT NOT NULL CHECK (light_changes IN ('start-again', 'carry-on')),
    created_at      DOUBLE PRECISION NOT NULL,
    created_by      TEXT NOT NULL,
    changed_at      DOUBLE PRECISION NOT NULL,
    changed_by      TEXT NOT NULL
);

DELETE FROM frame_setup_sittings;
