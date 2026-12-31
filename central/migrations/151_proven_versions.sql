-- Decision 0053: a version that does not come up goes back. `proven_deployment_id` is the last version a
-- Node ran well on (NULL: none seen yet; the first look at a running Node writes it). `went_back_*` is
-- the last time Central put a Node back: from which version, when and why, until a version is chosen for
-- it again. `starts_counted_from`: starts up to then do not count against the version (Central had not
-- downloaded it, or the Node was heard running). Written only by central/infra/player_versions.py. Forward-only.
ALTER TABLE devices
    ADD COLUMN proven_deployment_id UUID REFERENCES node_releases(deployment_id),
    ADD COLUMN starts_counted_from DOUBLE PRECISION,
    ADD COLUMN went_back_from UUID REFERENCES node_releases(deployment_id),
    ADD COLUMN went_back_at DOUBLE PRECISION,
    ADD COLUMN went_back_because TEXT
        CHECK (went_back_because IN ('player_down', 'cannot_draw', 'never_started', 'start_unfinished')),
    ADD CHECK ((went_back_from IS NULL) = (went_back_at IS NULL)
               AND (went_back_from IS NULL) = (went_back_because IS NULL));
