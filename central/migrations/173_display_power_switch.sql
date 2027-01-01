-- Decision 0065: a display an external controller switches. `power_switch` is the Home Assistant switch that is
-- this display's (NULL: none chosen yet), kept while another method is chosen; the display carries it with its
-- other power settings. The rules live in app code (central/infra/display_store.py). Forward-only.
ALTER TABLE displays DROP CONSTRAINT displays_power_method_check;
ALTER TABLE displays ADD CONSTRAINT displays_power_method_check
    CHECK (power_method IN ('hdmi-cec', 'ddc-ci', 'signal-off', 'external-controller'));
ALTER TABLE displays ADD COLUMN power_switch TEXT NULL CHECK (power_switch LIKE 'switch.%');
