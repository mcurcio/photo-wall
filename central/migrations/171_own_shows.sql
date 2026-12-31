-- Decision 0063: the show a Node keeps of its own, one row per Node that has one. `source_ref` is the saved
-- Photo source revision it shows; a source saved again moves the row to its new revision, as it moves Scenes
-- (central/source_names.py), and a source a Node shows cannot be deleted. `seconds` is each photo's turn.
-- What is sent to the Node is worked out from this and the rest of Central's settings, never stored.
-- Written only by central/infra/own_show_store.py. Forward-only.
CREATE TABLE own_shows (
  device_id TEXT PRIMARY KEY REFERENCES devices(device_id) ON DELETE CASCADE,
  source_ref TEXT NOT NULL REFERENCES media_sources(source_ref),
  seconds DOUBLE PRECISION NOT NULL CHECK (seconds BETWEEN 5 AND 86400),
  created_at DOUBLE PRECISION NOT NULL,
  created_by TEXT NOT NULL,
  changed_at DOUBLE PRECISION NOT NULL,
  changed_by TEXT NOT NULL);
CREATE INDEX own_shows_source ON own_shows (source_ref);
