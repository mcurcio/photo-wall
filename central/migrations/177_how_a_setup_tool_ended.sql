-- Decisions 0048 and 0066, amended: a tool that ended keeps its row, which says how, until the next one opens; and
-- what was said of the TV's settings is kept as it is said, so a page that closes loses none of it.
-- `ended`: how (central/frame_setup/tools.py `ENDINGS`, 'left', 'display-gone'), its moment being `lease_until`;
-- null with the lease past: the open page fell silent. Nobody reads an ended row as one under way.
-- `frame_setup_said`: said of the checklist at a Frame on a Display and not handed in yet, by the control it names.
-- Plain statements, forward-only.
ALTER TABLE frame_setup_sittings ADD COLUMN ended TEXT NULL CHECK (length(ended) BETWEEN 1 AND 32);
CREATE TABLE frame_setup_said (
    frame_id    TEXT NOT NULL REFERENCES frames(id) ON DELETE CASCADE,
    display_id  UUID NOT NULL REFERENCES displays(id) ON DELETE CASCADE,
    lines       JSONB NOT NULL CHECK (jsonb_typeof(lines) = 'object'),
    created_at  DOUBLE PRECISION NOT NULL,
    created_by  TEXT NOT NULL,
    changed_at  DOUBLE PRECISION NOT NULL,
    changed_by  TEXT NOT NULL,
    PRIMARY KEY (frame_id, display_id)
);
