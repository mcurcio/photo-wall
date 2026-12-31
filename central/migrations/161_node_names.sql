-- Decision 0062: a person can name a Node. NULL: not named, so it is called by the Frames it feeds
-- (central/fleet/node_names.py). `named_at` and `named_by` say who named it: a name is no step of an
-- Install, whose steps `changed_at` times. Two Nodes in use never have one name, ignoring case; a retired
-- one keeps its name and leaves it free. Written only by central/registry.py `name_node`. Forward-only.
ALTER TABLE devices
    ADD COLUMN name TEXT CHECK (length(name) BETWEEN 1 AND 60),
    ADD COLUMN named_at DOUBLE PRECISION,
    ADD COLUMN named_by TEXT,
    ADD CHECK ((named_at IS NULL) = (named_by IS NULL) AND (name IS NULL OR named_at IS NOT NULL));
CREATE UNIQUE INDEX devices_name ON devices (lower(name)) WHERE retired_at IS NULL;
