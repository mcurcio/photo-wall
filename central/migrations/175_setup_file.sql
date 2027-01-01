-- Decision 0066 §6: a newer setup file (the words of a Frame's setup) without a release. Written and read by
-- central/infra/setup_file_store.py; what of a file can be used is central/frame_setup/newer.py's.
--
-- * `setup_file_found`: one row, the file last read from the repository, whole and as written, with its ETag.
--   The media worker's look writes it; nobody else does, so it names no person.
-- * `setup_file_uses`: append-only. A person took a file ("Use the new steps"); "Go back" withdraws the newest
--   standing row. The newest standing row is in use where its number is above the built-in file's.
-- * A tool in use keeps the file it opened with. NULL: opened before this; it reads the one in use.
-- Plain statements, forward-only.
CREATE TABLE setup_file_found (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    number    INTEGER NOT NULL CHECK (number >= 1),
    document  JSONB NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    etag      TEXT NULL,
    found_at  DOUBLE PRECISION NOT NULL
);

CREATE TABLE setup_file_uses (
    use_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    number        INTEGER NOT NULL CHECK (number >= 1),
    document      JSONB NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    at            DOUBLE PRECISION NOT NULL,
    created_by    TEXT NOT NULL,
    withdrawn_at  DOUBLE PRECISION NULL,
    withdrawn_by  TEXT NULL,
    CHECK ((withdrawn_at IS NULL) = (withdrawn_by IS NULL))
);

ALTER TABLE frame_setup_sittings ADD COLUMN file_number INTEGER NULL CHECK (file_number >= 1);
