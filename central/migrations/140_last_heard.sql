-- Decision 0038, a Node's "last heard": Central's time (its worker's clock) of its last read of the Node
-- that the Node's bus answered, told by the Node's link once, when it loses the Node
-- (central/infra/node_link_store.py `unreached`), never per read; it only moves forward. NULL: Central
-- has lost no link since it last read the Node, or never read it. No back-fill: the views show it only
-- while the Node reads Offline. `linked_changed_at` was written by presence and read by nothing (its CHECK
-- goes with it). Plain statements, no trigger or function, forward-only.
ALTER TABLE node_links ADD COLUMN last_heard_at DOUBLE PRECISION;
ALTER TABLE node_links DROP COLUMN linked_changed_at;
