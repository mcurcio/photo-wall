-- Decision 0055 (spare photos): the photos each Frame showed last in a Scene, newest first, whichever
-- pass they were in (central/infra/shown_history_store.py `last_shown_in`), read from the top of
-- this index each planning pass.
--
-- Plain statements only: no trigger, stored procedure or function. Forward-only (central/db.py).

CREATE INDEX shown_photos_by_frame ON shown_photos(frame_id, scene_id, starts_at DESC);
