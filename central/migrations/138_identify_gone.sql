-- 138_identify_gone.sql: Identify is removed (owner, 2026-12-11: "Remove"), so a Player's show state
-- keeps no request for it. Plain statement, forward-only.

ALTER TABLE player_show_state DROP COLUMN identify;
