-- Decision 0041: display setup. The correction a Display's picture carries, each setup run, what each
-- part was found by, and what the house learns once for every run after it. One repository writes and
-- reads them (central/infra/display_setup_store.py `PgDisplaySetup`), apart from `displays.correction`,
-- which is part of the Display's picture (central/infra/picture_columns.py).
--
-- * `displays.correction`: the tone curves and colour matrix (contracts/display_correction.py, its
--   wire JSON); NULL is no correction.
-- * `display_setup_runs`: one row per run, keyed by its id: the Frame and Display, who started it, its
--   state and each step's record (`steps`, JSON), the card's cells on the meter's picture, and the
--   lamp asks it holds now (`lamp_asks`, contracts/central_api.py `LampAsks` JSON; NULL when it asks
--   nothing), which Central's hub state `lamp-asks` serves. At most one run is open per Display.
-- * `display_found`: per Display and part, what that part was found by (central/display_setup/model.py
--   `Found`), written when the person keeps a run's result (Done) and only then.
-- * `lamp_tables`: per Frame and room light, the light's measured effect at the Frame (its table of
--   card lux by level, glare, spread), kept as soon as a run measured it.
-- * `daylight_samples`: the clear-sky samples the virtual sun is fitted over, per Frame.
-- * `camera_corrections`: per display model (maker, product), Exact colour's camera correction.
-- Plain statements, forward-only.
ALTER TABLE displays ADD COLUMN correction JSONB NULL CHECK (jsonb_typeof(correction) = 'object');

CREATE TABLE display_setup_runs (
    run_id      UUID PRIMARY KEY,
    frame_id    TEXT NOT NULL REFERENCES frames(id) ON DELETE CASCADE,
    display_id  UUID NOT NULL REFERENCES displays(id) ON DELETE CASCADE,
    session_id  UUID NOT NULL,
    state       TEXT NOT NULL CHECK (state IN ('running', 'waiting-for-person', 'kept', 'reverted',
                                                'stopped', 'failed')),
    steps       JSONB NOT NULL CHECK (jsonb_typeof(steps) = 'array'),
    result      JSONB NULL CHECK (jsonb_typeof(result) = 'object'),
    card_cells  INTEGER[] NOT NULL,
    lamp_asks   JSONB NULL CHECK (jsonb_typeof(lamp_asks) = 'object'),
    failure     TEXT NULL,
    started_at  DOUBLE PRECISION NOT NULL,
    ended_at    DOUBLE PRECISION NULL,
    started_by  TEXT NOT NULL
);
CREATE UNIQUE INDEX display_setup_runs_open ON display_setup_runs (display_id)
    WHERE state IN ('running', 'waiting-for-person');
CREATE INDEX display_setup_runs_frame ON display_setup_runs (frame_id, started_at DESC);

CREATE TABLE display_found (
    display_id UUID NOT NULL REFERENCES displays(id) ON DELETE CASCADE,
    part       TEXT NOT NULL,
    how        TEXT NOT NULL,
    against    TEXT NOT NULL,
    spread     DOUBLE PRECISION NULL,
    run_id     UUID NULL,
    at         DOUBLE PRECISION NOT NULL,
    note       TEXT NULL,
    PRIMARY KEY (display_id, part)
);

CREATE TABLE lamp_tables (
    frame_id   TEXT NOT NULL REFERENCES frames(id) ON DELETE CASCADE,
    light_id   TEXT NOT NULL,
    lamp       JSONB NOT NULL CHECK (jsonb_typeof(lamp) = 'object'),
    run_id     UUID NOT NULL,
    at         DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (frame_id, light_id)
);

CREATE TABLE daylight_samples (
    id         BIGSERIAL PRIMARY KEY,
    frame_id   TEXT NOT NULL REFERENCES frames(id) ON DELETE CASCADE,
    sample     JSONB NOT NULL CHECK (jsonb_typeof(sample) = 'object'),
    at         DOUBLE PRECISION NOT NULL
);
CREATE INDEX daylight_samples_frame ON daylight_samples (frame_id, at);

CREATE TABLE camera_corrections (
    maker      TEXT NOT NULL,
    product    INTEGER NOT NULL,
    matrix     JSONB NOT NULL CHECK (jsonb_typeof(matrix) = 'array'),
    run_id     UUID NOT NULL,
    at         DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (maker, product)
);
