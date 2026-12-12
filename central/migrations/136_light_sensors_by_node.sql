-- 136_light_sensors_by_node.sql (decision 0038, step 4): a Pi's light sensor is stated by the Node's
-- HostCore, so a reference with source 'pi' names the Node (`device_id`), not its Player. Players and
-- Nodes are one to one (`players_device_id_unique`), so no two references meet on one address. An
-- address no Player has stays as it is. The document's revision and the room-lights change number stay:
-- nothing a Player draws changed. Plain statements, no trigger or function, forward-only.
UPDATE room_light_facts f SET address = p.device_id, changed_at = extract(epoch FROM clock_timestamp()),
                              changed_by = 'central'
FROM players p WHERE f.source = 'pi' AND f.address = p.id;

-- The setup document (central/infra/room_light_rows.py `_RoomLightSetup`): a reported light's reporter,
-- a Sensor's `at` and a colour sensor's `at`.
UPDATE singletons SET document = jsonb_set(document, '{lights}', (
    SELECT jsonb_object_agg(e.key, CASE WHEN p.id IS NULL THEN e.value
                                        ELSE jsonb_set(e.value, '{light,reporter,address}', to_jsonb(p.device_id)) END)
    FROM jsonb_each(document->'lights') e LEFT JOIN players p
      ON e.value->'light'->'reporter'->>'source' = 'pi' AND e.value->'light'->'reporter'->>'address' = p.id)),
    changed_at = extract(epoch FROM clock_timestamp()), changed_by = 'central'
WHERE name = 'room_light_setup' AND EXISTS (
    SELECT 1 FROM jsonb_each(document->'lights') e JOIN players p
      ON e.value->'light'->'reporter'->>'source' = 'pi' AND e.value->'light'->'reporter'->>'address' = p.id);
UPDATE singletons SET document = jsonb_set(document, '{sensors}', (
    SELECT jsonb_object_agg(e.key, CASE WHEN p.id IS NULL THEN e.value
                                        ELSE jsonb_set(e.value, '{at,address}', to_jsonb(p.device_id)) END)
    FROM jsonb_each(document->'sensors') e LEFT JOIN players p
      ON e.value->'at'->>'source' = 'pi' AND e.value->'at'->>'address' = p.id)),
    changed_at = extract(epoch FROM clock_timestamp()), changed_by = 'central'
WHERE name = 'room_light_setup' AND EXISTS (
    SELECT 1 FROM jsonb_each(document->'sensors') e JOIN players p
      ON e.value->'at'->>'source' = 'pi' AND e.value->'at'->>'address' = p.id);
UPDATE singletons SET document = jsonb_set(document, '{colour_sensors}', (
    SELECT jsonb_object_agg(e.key, CASE WHEN p.id IS NULL THEN e.value
                                        ELSE jsonb_set(e.value, '{at,address}', to_jsonb(p.device_id)) END)
    FROM jsonb_each(document->'colour_sensors') e LEFT JOIN players p
      ON e.value->'at'->>'source' = 'pi' AND e.value->'at'->>'address' = p.id)),
    changed_at = extract(epoch FROM clock_timestamp()), changed_by = 'central'
WHERE name = 'room_light_setup' AND EXISTS (
    SELECT 1 FROM jsonb_each(document->'colour_sensors') e JOIN players p
      ON e.value->'at'->>'source' = 'pi' AND e.value->'at'->>'address' = p.id);
