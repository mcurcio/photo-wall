-- Decision 0050: tell a person when something stays wrong. One repository
-- (central/infra/problem_store.py `PgProblems`), each row with its audit fields (decision 0034).
--
-- * `problems`: one row per thing that needs a person, from the look that first saw it until it was
--   over. Its key is (layer, subject, part, code) (central/problems/model.py `ProblemKey`); at most one
--   open row per key. `title` and `text` are the words as last seen. `away_since`: since when it was not
--   seen wrong; `told_at`: when a message about it was first queued. Written only when one of them
--   changes (decision 0033), and kept 90 days after it ended.
-- * `notification_channels`: where messages go. `address` is a secret, written and never served
--   (as Immich's key, decision 0020). `last_tried_at`, `last_outcome`: its newest send.
-- * `problem_messages`: a transactional outbox, one row per message to one channel. `may_have_arrived`:
--   a try was begun and is not known to have failed. Sent, given up, or due at `next_try_at`.
-- * `singletons` 'notifications': the house's three choices.
-- The vocabularies are code's, so no CHECK names them. Plain statements, forward-only.
CREATE TABLE problems (
    id         UUID PRIMARY KEY,
    layer      TEXT NOT NULL,
    subject    TEXT NOT NULL,
    part       TEXT NOT NULL,
    code       TEXT NOT NULL,
    title      TEXT NOT NULL,
    text       TEXT NOT NULL,
    began_at   DOUBLE PRECISION NOT NULL,
    away_since DOUBLE PRECISION NULL,
    told_at    DOUBLE PRECISION NULL,
    ended_at   DOUBLE PRECISION NULL,
    created_at DOUBLE PRECISION NOT NULL,
    created_by TEXT NOT NULL,
    changed_at DOUBLE PRECISION NOT NULL,
    changed_by TEXT NOT NULL
);
CREATE UNIQUE INDEX problems_open ON problems (layer, subject, part, code) WHERE ended_at IS NULL;
CREATE INDEX problems_ended ON problems (ended_at) WHERE ended_at IS NOT NULL;

CREATE TABLE notification_channels (
    id            UUID PRIMARY KEY,
    kind          TEXT NOT NULL,
    name          TEXT NOT NULL,
    address       TEXT NOT NULL,
    enabled       BOOLEAN NOT NULL,
    last_tried_at DOUBLE PRECISION NULL,
    last_outcome  TEXT NULL,
    created_at    DOUBLE PRECISION NOT NULL,
    created_by    TEXT NOT NULL,
    changed_at    DOUBLE PRECISION NOT NULL,
    changed_by    TEXT NOT NULL
);

CREATE TABLE problem_messages (
    id               UUID PRIMARY KEY,
    problem_id       UUID NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    channel_id       UUID NOT NULL REFERENCES notification_channels(id) ON DELETE CASCADE,
    kind             TEXT NOT NULL,
    title            TEXT NOT NULL,
    text             TEXT NOT NULL,
    link             TEXT NULL,
    attempts         INTEGER NOT NULL DEFAULT 0,
    may_have_arrived BOOLEAN NOT NULL DEFAULT FALSE,
    next_try_at      DOUBLE PRECISION NULL,
    sent_at          DOUBLE PRECISION NULL,
    given_up_at      DOUBLE PRECISION NULL,
    last_outcome     TEXT NULL,
    created_at       DOUBLE PRECISION NOT NULL,
    created_by       TEXT NOT NULL,
    changed_at       DOUBLE PRECISION NOT NULL,
    changed_by       TEXT NOT NULL,
    UNIQUE (problem_id, channel_id, kind),
    CHECK (num_nonnulls(next_try_at, sent_at, given_up_at) = 1)
);
CREATE INDEX problem_messages_due ON problem_messages (next_try_at) WHERE next_try_at IS NOT NULL;
CREATE INDEX problem_messages_channel ON problem_messages (channel_id);
