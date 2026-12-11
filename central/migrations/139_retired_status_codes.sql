-- 139_retired_status_codes.sql: a kept status (decision 0036, migration 132) may hold a problem code
-- Central no longer has: the six a Frame's word does not say any more (decision 0038). Such a row loses the
-- code alone: its word, its since and its audit fields stand, since nothing about the Frame changed, and the
-- scheduler's next `status` step keys it anew. Plain statement, forward-only.

UPDATE frame_status SET problem = NULL
WHERE problem IN ('pi-not-heard', 'pi-throttled', 'pi-storage-low', 'pi-clock-in-doubt', 'software-renderer',
                  'app-resource-exhausted');
