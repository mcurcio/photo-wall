-- 137_retired_once.sql (decision 0038, step 8): a Node and its Player are retired together, so
-- `devices.retired_at` says it for both and the Player's own mark goes. `players.authority_epoch`
-- stays: it ends a session that was open at the retirement. Plain statements, no trigger or function,
-- forward-only.

-- A Player marked retired alone (written before a retirement was its Node's, 134) retires its Node,
-- as Central's `retire_in` would have: the Player's time, one generation.
UPDATE devices d SET retired_at = p.retired_at, generation = d.generation + 1,
                     changed_at = extract(epoch FROM clock_timestamp()), changed_by = 'central'
FROM players p WHERE p.device_id = d.device_id AND p.retired_at IS NOT NULL AND d.retired_at IS NULL;

ALTER TABLE players DROP COLUMN retired_at;
