-- Decision 0061: All off, All on and Resume schedule can be pressed on a Pi's own page while Central is away,
-- so Central puts two words on one Frame in order. `power_said` is when the newest of them was said, whether
-- it holds the Frame or resumed its schedule (a hold's own row goes when it ends or is resumed). A Frame
-- nobody ever held has no row. `said_at` is Central's clock, or a Pi's for a press made there, never later
-- than Central's when it heard of it. Written only by central/infra/power_store.py.
--
-- `devices.power_press_id`: the last press of this Node that Central took up (NULL: none), which tells the
-- Node to drop it.
--
-- `power_holds.pressed_on`: where a hold was pressed. `source` stays 'console' on every row, because the
-- release before refuses any other and would then read no hold at all if Central is taken back to it; it
-- goes in a later release. Forward-only.
CREATE TABLE power_said (
  frame_id TEXT PRIMARY KEY REFERENCES frames(id) ON DELETE CASCADE,
  said_at DOUBLE PRECISION NOT NULL,
  created_at DOUBLE PRECISION NOT NULL,
  created_by TEXT NOT NULL,
  changed_at DOUBLE PRECISION NOT NULL,
  changed_by TEXT NOT NULL);
INSERT INTO power_said (frame_id, said_at, created_at, created_by, changed_at, changed_by)
SELECT frame_id, started_at, created_at, created_by, changed_at, changed_by FROM power_holds;

ALTER TABLE devices ADD COLUMN power_press_id UUID;

ALTER TABLE power_holds ADD COLUMN pressed_on TEXT NOT NULL DEFAULT 'console' CHECK (pressed_on IN ('console', 'pi'));
