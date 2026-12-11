-- 135_install_ends_on_the_node.sql (decision 0038, step 3): an Install ends with the reboot that carries
-- it, by what the Node states of itself, so its row names that reboot. Plain statements, no trigger or
-- function, forward-only.
ALTER TABLE devices ADD COLUMN install_request_id TEXT;       -- the reboot that carries this install
UPDATE devices SET install = NULL, changed_at = extract(epoch FROM clock_timestamp()), changed_by = 'central'
    WHERE install = 'restarting';                             -- asked the old way: nothing states their end; the version stays
ALTER TABLE devices ADD CONSTRAINT devices_install_request
    CHECK ((install IS NOT DISTINCT FROM 'restarting') = (install_request_id IS NOT NULL));
