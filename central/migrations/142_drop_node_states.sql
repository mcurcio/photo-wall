-- Decision 0042, step 2: what a Node states of itself leaves PostgreSQL. Each process that reads it
-- watches every Node itself and keeps it in memory (central/infra/node_state_mirror.py); the worker's
-- link still drains each state stream for its judges and keeps its cursor in `node_links`, but stores no
-- value. `node_states` (migration 119) has no writer and no reader left.
-- Plain statements, no trigger or function, forward-only.
DROP TABLE node_states;
