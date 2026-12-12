-- Decision 0038, steps 1 and 2. Which of a Node's pipes Central has read since the Node's bus
-- started: a link marks its pipe once it has read the pipe's streams and their epochs, in the
-- transaction that drops every state kept of an earlier bus (central/infra/node_link_store.py
-- `reached`), and takes the mark back when it loses the Node. No backfill: each link says so when it
-- starts. Plain statements, no trigger or function, forward-only.
ALTER TABLE node_links ADD COLUMN reached_pipes TEXT[] NOT NULL DEFAULT '{}'
    CHECK (reached_pipes <@ ARRAY['fleet', 'show']);
