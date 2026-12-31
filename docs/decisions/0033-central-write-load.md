# 0033 — Central's database write load: write what changed, keep node records a week

**Date:** 2026-11-15 · **Layer:** module (Central's pool check, node records, the app link, the job queue) · **Status:** accepted design, built on the branch `fix/central-write-load` (one pull request, two slices). **Decision owner:** the owner, in chat. His words below are his; everything not quoted from him is a design choice, not his ruling.

## The problem

| # | The owner's words | Source |
|---|---|---|
| P1 | "Central is inducing high db write load -- high iops over its iscsi store. Why?" | chat, 2026-11-15 |
| P2 | "Yes. That work is the highest priority." | chat, 2026-11-15 |

Measured on 2026-11-15 (read-only, on the replica): about 26 commits a second, most sessions waiting in COMMIT (each fsync over iSCSI takes 3 to 7 s), the 10 GiB volume 74% full. Two causes were in Central's own code:

1. **The pool check rewrote every row.** Every 15 minutes the 21,000-photo pool was read again and every row of `library_assets`, `asset_revisions` and `photo_pool_rows` was upserted, changed or not (`last_seen`, `seen_check`), plus a `photo_check_marks` row per mark: about 63,000 row writes a pass.
2. **Node records were never trimmed.** `node_display_exchanges` (1.0 M rows, 2.2 GB), `node_evidence` (929 k, 1.3 GB), `node_reconciliation_work` (929 k), the observation tables, `node_app_links` (278,167 rows of history, one current; 588 of the last 658 relinks restated it) and the media queue's finished jobs (392,000 of 410,000 job rows: the hourly purge covered the upkeep queues only).

## Decision

1. **A pass writes what changed, plus one page per step for what it saw** (`central/infra/photo_library_store.py` `record_step`). Stored facts are read without a lock and only the rows that differ are upserted; a guarded upsert (`ON CONFLICT DO UPDATE ... WHERE changed`) would still lock and log the unchanged row, so those rows are filtered out before the write. What a step saw, and each kind of mark, is one `photo_check_pages` row holding the ids. A photo that left Immich is in none of the pass's `seen` pages and is asked about and removed as before. Migration 112.
2. **Central keeps the current app link, not every link** (`central/fleet/node_app_links.py` `link_standing`, `admit`). One row per device generation. A link that restates the current one (equal but for nonce and sample time, the sample not earlier) or is older (the same kernel boot, a lower `(app_epoch, sampled_boottime_ms)`) writes nothing and answers 200, so the Pi's outbox clears. Migration 113.
3. **Node records are kept 7 days and trimmed in whole batches** (`central/infra/node_record_retention.py`), on the scheduler's `node-retention` step: 500 rows a batch, each its own transaction, no advisory lock, never inside the coordinator's locks. A batch is whole (exactly `batch_rows` rows or none), so a table commits a delete about twice an hour, never every tick. Execution events' retention (`retention`) follows the same rule, and every queue's finished jobs go through `central/infra/queue_ops.py` `FinishedJobs`. The loop has one home: `central/infra/batched_retention.py` `drain`.

**Why a week:** the owner, 2026-10-05 (said as a supposition, guidance): "having Central throw away good debugging and observability data is silly." The week itself is this design's choice. **Open question for the owner (general guidance): a week of node records for debugging, or only what Central itself reads?**

## What each retention keeps

| Table | Kept | Readers |
|---|---|---|
| `node_app_links` | each device generation's current link | the link loaders, the reconciler, a retry of the current nonce |
| `node_display_exchanges`, handoffs, withdrawals | 7 days; at any age, each current boot's newest 128 per Output; a handoff or withdrawal goes with its exchange | `node_display.py` (the newest per Output; a withdrawal looks through the newest 128), `node_acceptance.py` |
| `node_reconciliation_work`, `node_evidence` | 7 days; at any age: unfinished work, the evidence an Output loss names, every event | the reconciler, the losses' foreign key, the reboot audit |
| `node_host_observations`, `node_manager_observations` | 7 days; at any age, for each producer of a device's current or previous boot, its newest host sample and its newest 8 App Manager samples | `node_observations.py`: the newest per producer, the newest 8 |
| `procrastinate_jobs`, `procrastinate_events` | finished jobs 7 days, every queue | none |
| `execution_events` | between 10,000 and 15,000 newest | the Planner's and console's reads |

**Migration 113 truncates in place**: it locks the nine tables it empties (lock timeout 9 s, outlasting a 7 s COMMIT, under the 10 s statement timeout), raises its own statement timeout to 300 s for the copies (they read whole tables, never timed on the deployment's disk; past 300 s the start rolls back whole and the runbook's deploy steps say how to recover), copies aside what Central reads now (the table above, at any age), truncates, and inserts the copies back. Every index, constraint, foreign key and the `work_id` sequence stays; it drops the six immutability triggers, `node_app_links.superseded_at` and its nonce key, and adds four `received_at` indexes and the link's audit fields.

## Row writes an hour (estimate, from the 2026-11-15 measurements)

| Writer | Before | After |
|---|---|---|
| Pool check: 3 tables, 21,287 photos, 4 passes | 253,000 | 3 per changed photo |
| Pool check: marks, now pages | 54,600 | 250 |
| App links (27 relinks) | 55 | 6 |
| Node evidence, work, exchanges | 4,400 | 4,400 + 3,300 trimmed |
| Queue jobs and events | 2,900 | 2,900 + 1,900 trimmed |
| **In scope** | **315,000** | **about 13,000** |

Commits an hour in scope go from about 9,350 to 5,760 (execution events' retention: 3,600 to 6). The owner's symptom, sessions queued in COMMIT, is commits: this removes 3,600 of about 79,000 an hour. Out of scope and unchanged: the Pi's reports (`execution_events`, up to 28,600 commits an hour, branch `feat/player-standalone`), the Runtime saved every tick (3,600, `coordination.py`) and about 37,000 commits not yet attributed; they need an owner and a measurement on the primary.

## What this gives up

- **Node records from before the deploy go at once**, all but what Central reads now. Truncating frees the disk; batch deletes of 3.5 million rows would not.
- The database stops refusing UPDATE and DELETE on six node tables. A boot that is neither its device's current nor its previous one keeps nothing older than a week: its sessions on the device page show no last sample. A Pi silent for over a week keeps its last sample, its previous boot's, and its Outputs.
- Kept rows past the week (each kept boot's newest records, unfinished work, work an Output loss names) stay at the head of the `received_at` index and every trim walks past them. Their number is bounded by the fleet, not by time; a partial index on finished work would skip them but make every completion non-HOT.
- A Re-check that finds a photo still in Immich writes one `seen` page for it alone, not one per step. Such photos are rare (a photo left out of the paging but still matching), and the pages go when the check ends.
- While old pods run after the migration, their link admissions and check steps fail; the Pi and the queue retry. A resent link whose control receipt has since been replaced is refused as not current (409), where it was answered as a duplicate.
- An existing library row's `changed_at` is the last pass that saw it; existing pool rows carry the migration's time; a current link's `created_at` is its admission.
- The reconciler still scans the work table every tick: an index on unfinished work would make every completion a full (non-HOT) update.
- **Not trimmed:** `node_link_records` (51 MB): the runbook gives it to E5; its reader needs the newest record per key at any age.

## Amended 2026-12-15: the quiet install's statement count

| # | The owner's words | Source |
|---|---|---|
| P3 | "My deployed photo-wall instance is making almost 500 database queries per minute, even though my installation is pretty quiet at the moment." | chat, 2026-12-15 |
| P4 | "Can we do all of them?" (the fixes below, and the console's poll, which follows on its own) | chat, 2026-12-15 |

Measured on a local Central and worker with `pg_stat_statements` (top-level statements, one enrolled Player asking the time once a second, no hub): **565 statements and 118 transactions a minute before, 320 and 48 after** (that run also polled for jobs every 30 s, about 20 statements a minute of the drop, which this change no longer makes: see 3). Each source and its fix:

1. **The Player's time, once a second, read the database** (`player/service.py` `_time_loop`): each ask named its Player by its token in a transaction of its own, five statements, 300 a minute per Pi. Which Player a token names is now kept in the web process until an enrolment or a retirement commits (`central/infra/player_identities.py` `PlayerIdentities`, on the NOTIFY `photo_wall_player_identity` that both send, `notify_identity_changed_in`). Kept only while its LISTEN is up (`CommitWakes.listening`); a refusal is never kept. A Player's session socket also wakes on that NOTIFY, so a retirement heard after the state's own wake still ends the session.
2. **Every transaction set its two limits** (`SET LOCAL lock_timeout`, `statement_timeout`): two of a one-row lookup's five statements. They are now the pool's connection options, set once when each connects (`central/db.py` `request_options`); the limits are unchanged and a migration still sets its own.
3. **Both Procrastinate workers ask for a job every 5 s** although a job deferred to run now wakes them by NOTIFY. Left as it is: a worker asks again only on a NOTIFY or that poll, never when a job ends, so a job held back by its lock (a check queued while the same check runs) or due a moment later waits for the next poll. At 30 s, the Immich connection's re-check after a changed address missed its 15 s (`test_immich_connection.py`); the poll is what bounds that wait.

Not measured here and unchanged: what a Pi's bus writes (`node_states`, a transaction per drained batch) and what each photo change costs (an observation, the session's state). The open console's 5 s poll (`/v1/operator/snapshot` and Home, about 450 statements a minute on an empty install) is the next change.

## Amended 2026-12-31: a playing wall's repeated work

The owner asked for "optimizations that improve performance or resource usage" (chat, 2026-12-31). The amendment above measured a quiet install; this one measures a wall that plays, and removes work done again though nothing had changed.

Measured on one 4-core x86 machine: a hub, a Node bus, Central, the worker, PostgreSQL and the Player, one Frame, 21,000 photos in a Scene of one-hour turns with 40-second videos in a Scene over it. Each figure is 120 s after a 7-minute warm-up. Five builds (the old one, and each change added in turn) ran side by side on that machine and one PostgreSQL, twice, started in opposite orders; both runs are shown. So compare the columns, not the absolute values. This is a busy wall, a new video every 40 s; a quiet one saves less. No console was open, and there was no Home Assistant, second Frame or second Pi.

| A minute, or thousandths of one core | Before | After |
|---|---|---|
| SQL statements, BEGIN and COMMIT included | 3,675 and 3,315 | 1,865 and 1,875 |
| Transactions committed | 514 and 479 | 223 and 232 |
| KB PostgreSQL sends to Central and the worker | 4,742 and 4,105 | 1,645 and 1,647 |
| PostgreSQL's time without lock waits, ms | 794 and 789 | 523 and 608 |
| Waiting for the planning locks, ms | 661 and 503 | 285 and 425 |
| Central's CPU | 24.6 and 26.3 | 21.2 and 23.2 |
| The worker's CPU | 16.1 and 17.6 | 12.7 and 14.0 |
| The Player's CPU | 37.2 and 41.7 | 27.0 and 31.4 |

Central's CPU fell by about 3 in both runs, not far above the 2 by which like builds differ. The old build planned 20 times in each window, the new one 16 and 17: a repeated pass saved is part of the change. Memory, the hub's CPU and the length of a scheduler tick (about 200 ms) did not change beyond the runs' own spread, and the WAL written varied too much between runs to say. Each source and its fix:

1. **A sparse line was ranked again at each depth** (`central/media_repository.py` `PgSceneLines`). While few of a Scene's photos are measured, the Planner reads its line again at twice the depth, and each read ranked the whole pool. A pass keeps the ranking it has. It shows most with few photos measured: there (one run of each, 150 s of warm-up) a tick fell from 356 to 212 ms and PostgreSQL's time, lock waits included, from 3,359 to 1,427 ms a minute. With every photo measured, as in the table, no ranking is saved, and PostgreSQL sends about 150 KB a minute more, since at least 64 photos are read each time.
2. **Each stored plan offer was read and parsed on every pass, settle, status, delivery and readiness report**, though an offer never changes; it was 58 to 59% of what PostgreSQL sent. Each process keeps what it read, by the row's version (`central/infra/plan_offer_store.py`).
3. **Readers woke for what they do not read.** Every commit to a Player's state woke the scheduler, its own tick's included, the worker's hub work and both processes' watch of the Nodes, which read who is enrolled and what is bound. The scheduler no longer hears its own tick (`BY_THE_TICK`), and equipment changes have a channel of their own (`central/infra/equipment_wakes.py`). This is about 90% of the fall in statements and nearly all of the fall in transactions.
4. **The Player read every file its plan had secured whole every 10 s to verify it, and took a whole frame turn each millisecond while the GPU drew.** It now asks whether a file was touched and reads the bytes every 10 minutes or after a failure (`player/cache.py`), and asks the fence alone (`PlaneRenderer.waiting`). The table's Player has no GPU, so it shows the first alone (and no 10-minute read fell inside the window). The second was timed apart on the same x86 machine with a stand-in GPU (Python's own cost, no driver): a poll went from 37 to 149 µs down to 1.3 µs. What that saves on a Pi is **not measured**.

What it gives up:

- Damage to a cached file that changes neither its size nor its times (a failing disk) is noticed within about 10 minutes, not 10 s, unless a decode or integrity failure comes first.
- A Pi's changed address reaches Home Assistant's door within a minute; before, the next plan's commit carried it, if one came sooner.
- A Player whose planning fails twice running is tried again at the next wake or planned tick, at most a minute later. Before, it was tried a second later whenever that tick had written anything.
- Which offers exist and at which version is still asked of the table each time, so a pass is not free of the database; decision 0034 and its follow-ups own that.
