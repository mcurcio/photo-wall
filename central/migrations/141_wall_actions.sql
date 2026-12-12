-- Decision 0036, As built: slice 3: the wall's everyday actions on what a Frame shows. Three tables,
-- one repository (central/infra/wall_action_store.py `PgWallActions`, the only writer and reader),
-- each row with its audit fields; every write is recorded under the Coordination lock and its commit
-- wakes the scheduler, whose next planning pass applies it (central/planner.py `project(actions=...)`).
--
-- * `frame_skips`: one row per Skip or Previous, keyed by the console's request id (a double tap is one
--   skip): the Frame, when, the layer withdrawn (`skipped`, its assignment id), the photo it showed
--   (`avoid`) and, for Previous, the photo to bring back (`prefer`). Trimmed a day after `at` by the
--   scheduler's retention.
-- * `frame_pauses`: one row per pause, keyed by the console's request id: its Frames, each Frame's
--   layer on screen when it was asked, kept whole (`held`, JSON), from `started_at` until `ends_at`,
--   or `ended_at` when a person said Carry on. Trimmed a day after it ended.
-- * `never_show`: one row per listed photo, keyed by its connection and Immich asset (every revision of
--   it; `library_assets`' key), `entry_id` the console's request id. Show again deletes the row; each
--   change is one `events` row ('never-show', 'show-again'), kept a week like every event.
-- Plain statements, no trigger or function, forward-only.
CREATE TABLE frame_skips (
    skip_id    UUID PRIMARY KEY,
    frame_id   TEXT NOT NULL REFERENCES frames(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('skip', 'previous')),
    at         DOUBLE PRECISION NOT NULL,
    skipped    TEXT NOT NULL,
    avoid      TEXT NOT NULL,
    prefer     TEXT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    created_by TEXT NOT NULL,
    changed_at DOUBLE PRECISION NOT NULL,
    changed_by TEXT NOT NULL,
    CHECK ((kind = 'previous') = (prefer IS NOT NULL))
);
-- The planning pass reads the skips of the last day, and retention walks them from the oldest.
CREATE INDEX frame_skips_at ON frame_skips (at);

CREATE TABLE frame_pauses (
    pause_id   UUID PRIMARY KEY,
    frame_ids  TEXT[] NOT NULL CHECK (cardinality(frame_ids) > 0),
    held       JSONB NOT NULL CHECK (jsonb_typeof(held) = 'array'),
    started_at DOUBLE PRECISION NOT NULL,
    ends_at    DOUBLE PRECISION NOT NULL CHECK (ends_at > started_at),
    ended_at   DOUBLE PRECISION NULL CHECK (ended_at >= started_at),
    created_at DOUBLE PRECISION NOT NULL,
    created_by TEXT NOT NULL,
    changed_at DOUBLE PRECISION NOT NULL,
    changed_by TEXT NOT NULL
);
-- When a pause stops holding (its Carry on, else its end): the planning pass and retention read by it.
CREATE INDEX frame_pauses_until ON frame_pauses ((COALESCE(ended_at, ends_at)));

CREATE TABLE never_show (
    entry_id       UUID PRIMARY KEY,
    connection_ref TEXT NOT NULL,
    upstream_id    UUID NOT NULL,
    listed_at      DOUBLE PRECISION NOT NULL,
    created_at     DOUBLE PRECISION NOT NULL,
    created_by     TEXT NOT NULL,
    changed_at     DOUBLE PRECISION NOT NULL,
    changed_by     TEXT NOT NULL,
    UNIQUE (connection_ref, upstream_id)
);

ALTER TABLE events DROP CONSTRAINT events_kind_check;
ALTER TABLE events ADD CONSTRAINT events_kind_check
    CHECK (kind IN ('record', 'gap', 'link-action', 'refusal', 'frame-status', 'never-show', 'show-again'));
