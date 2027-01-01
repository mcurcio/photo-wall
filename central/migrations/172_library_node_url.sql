-- Decision 0063: where the Nodes find the deployment's Immich when Central's own address for it works only
-- where Central runs (a name inside its cluster). NULL: they use `url` too. Set and cleared with the managed
-- connection (central/photo_library/provisioning.py), read only for a Node's own show
-- (central/infra/own_show_store.py). Forward-only.
ALTER TABLE library_connections ADD COLUMN node_url TEXT;
