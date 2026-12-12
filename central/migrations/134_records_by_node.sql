-- 134_records_by_node.sql (decision 0038, step 4): Central's records of an HDMI port, the Frame
-- bound to it, what was sent to it and a Position trial on it belong to the Node (`device_id`), not
-- to its Player. Players and Nodes are one to one (`players_device_id_unique`), so no two rows meet
-- on one key. A row's audit columns stay as they are: only its key changed. Plain statements, no
-- trigger or function, forward-only.

-- Every Player has its Node's row (a demo Player, or one that enrolled without a boot offer, had
-- none). No serial: it was never offered.
INSERT INTO devices (device_id, first_seen, last_seen, generation, retired_at, created_at, created_by, changed_at,
                     changed_by)
SELECT p.device_id, p.registered_at, p.last_seen, 1, p.retired_at, p.created_at, p.created_by,
       extract(epoch FROM clock_timestamp()), 'central'
FROM players p ON CONFLICT (device_id) DO NOTHING;
ALTER TABLE players ADD CONSTRAINT players_node FOREIGN KEY (device_id) REFERENCES devices (device_id);

-- The new key, filled while the old one is there.
ALTER TABLE outputs ADD COLUMN device_id TEXT;
ALTER TABLE frames ADD COLUMN device_id TEXT;
ALTER TABLE picture_history ADD COLUMN device_id TEXT;
ALTER TABLE frame_trials ADD COLUMN device_id TEXT;
UPDATE outputs t SET device_id = p.device_id FROM players p WHERE p.id = t.player_id;
UPDATE frames t SET device_id = p.device_id FROM players p WHERE p.id = t.player_id;
UPDATE picture_history t SET device_id = p.device_id FROM players p WHERE p.id = t.player_id;
UPDATE frame_trials t SET device_id = p.device_id FROM players p WHERE p.id = t.player_id;

-- The old key goes, with the constraints and indexes made on it; a Frame's binding names a port, so
-- it goes before the ports' key.
ALTER TABLE frames DROP CONSTRAINT frames_binding_output;
DROP INDEX frames_one_per_output;
DROP INDEX picture_history_sent;
ALTER TABLE frames DROP CONSTRAINT frames_binding_both, DROP COLUMN player_id;
ALTER TABLE picture_history DROP CONSTRAINT picture_history_check1, DROP COLUMN player_id;
ALTER TABLE frame_trials DROP COLUMN player_id;
ALTER TABLE outputs DROP CONSTRAINT outputs_pkey, DROP COLUMN player_id;

ALTER TABLE outputs
    ALTER COLUMN device_id SET NOT NULL,
    ADD CONSTRAINT outputs_node FOREIGN KEY (device_id) REFERENCES devices (device_id),
    ADD CONSTRAINT outputs_pkey PRIMARY KEY (device_id, output_id);
ALTER TABLE frames
    ADD CONSTRAINT frames_binding_both CHECK ((device_id IS NULL) = (output_id IS NULL)),
    ADD CONSTRAINT frames_binding_output FOREIGN KEY (device_id, output_id) REFERENCES outputs (device_id, output_id);
CREATE UNIQUE INDEX frames_one_per_output ON frames (device_id, output_id) WHERE device_id IS NOT NULL;
ALTER TABLE picture_history
    ADD CONSTRAINT picture_history_node FOREIGN KEY (device_id) REFERENCES devices (device_id) ON DELETE CASCADE,
    ADD CONSTRAINT picture_history_sent_port CHECK (
        (kind = 'sent') = (device_id IS NOT NULL AND output_id IS NOT NULL AND picture_change IS NOT NULL));
CREATE UNIQUE INDEX picture_history_sent ON picture_history (device_id, output_id, picture_change) WHERE kind = 'sent';
-- `authority_epoch` stays: the Player's session a trial is for.
ALTER TABLE frame_trials
    ALTER COLUMN device_id SET NOT NULL,
    ADD CONSTRAINT frame_trials_node FOREIGN KEY (device_id) REFERENCES devices (device_id);
