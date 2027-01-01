-- Decision 0066: a Frame's setup as a toolbox. The matches made before it stay and count.
--
-- * `setup_matches` says what each match was made with: the tool, Central's version and the setup file's
--   number. NULL: made before this, or a value typed by hand.
-- * A sitting under way was made of parts that are tools now, so it ends; what it kept is kept.
-- * What is no longer asked is withdrawn (a match is never deleted): the screen's own light at full (`own-light`), and "Does it look like a
--   print?" but for its glowing blacks, which said the glass or the black shows: now the look for lamps in
--   the glass. "I can't find these settings" could not be told.
-- * A display state opened by "Deeper evenings" is one whose own light changed.
-- Plain statements, forward-only.
ALTER TABLE setup_matches
    ADD COLUMN tool TEXT NULL,
    ADD COLUMN central_version TEXT NULL,
    ADD COLUMN file_number INTEGER NULL CHECK (file_number >= 1);

DELETE FROM frame_setup_sittings;
UPDATE setup_matches SET withdrawn_at = extract(epoch FROM clock_timestamp()), withdrawn_by = 'central'
WHERE withdrawn_at IS NULL AND (kind = 'own-light' OR (kind = 'print' AND seen->>'answer' IS DISTINCT FROM 'blacks-glow'));
UPDATE setup_matches SET kind = 'glass', seen = '{"kind": "glass", "answer": "yes"}'::jsonb 
WHERE kind = 'print' AND withdrawn_at IS NULL;
UPDATE setup_matches SET seen = seen - 'paper' WHERE kind IN ('plainest', 'steady');
UPDATE setup_matches SET seen = jsonb_set(seen, '{answer}', '"unsure"')
WHERE kind = 'plainest' AND seen->>'answer' = 'cannot';
UPDATE setup_matches SET seen = jsonb_set(seen, '{reason}', '"light"') WHERE kind = 'state' AND seen->>'reason' = 'deeper';
