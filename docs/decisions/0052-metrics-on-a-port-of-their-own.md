<!-- page-kind: decision -->
# 0052 — Metrics on a port of their own

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** built for the owner's review; merging accepts it. **Layer:** module (one adapter in Central's infrastructure, `central/infra/metrics.py`). **Builds on:** [0038](0038-the-node-api-and-what-each-view-shows.md) (what each layer says), [0050](0050-tell-a-person-when-something-stays-wrong.md) (problems, and who is told).

**Decision owner:** the owner, who asked for the dependability and observability track on 2026-12-31. Every choice below is the agent's, and can be changed.

## The problem

[0050](0050-tell-a-person-when-something-stays-wrong.md) tells a person what is wrong while Central runs. It cannot say that Central itself is down, and it keeps no numbers: how hot a Node has been this week is not known anywhere.

## Decision

Central can answer Prometheus, the common tool for both. A deployment that runs one names a port in `PHOTO_WALL_METRICS_PORT`; without it nothing is served and nothing changes.

| | Choice | Why |
|---|---|---|
| Format and server | the official `prometheus-client` | the text format is not ours to write |
| Where | a port of its own, never the console's | it asks nobody who they are, and it names Frames and Nodes |
| What | what the pages already say: each Node online, its Player running, its own readings, each Frame's word, open problems, messages waiting, the scheduler's steps | one look (`fleet_look.py`) serves the page, the message and the number, so they agree |
| When | at a scrape, and nothing is kept | Prometheus is the history. No writes ([0033](0033-central-write-load.md)) |
| A look that fails | `photo_wall_look_ok 0`, and its numbers are left out | an old number shown as new misleads |
| A Node not heard | `photo_wall_node_online 0` and nothing else | the same |

**What a deployment should watch from outside:** Central not answering the scrape, `photo_wall_look_ok`, `photo_wall_scheduler_running` and `photo_wall_problem_watch_ok`. Everything else is already Photo Wall's own to tell ([0050](0050-tell-a-person-when-something-stays-wrong.md)), and alerting on it twice sends two messages for one cause.

## What it costs, and what it leaves out

- One look at the database a scrape, the size of the Hardware page's.
- A Node puts its readings when a band changes, at most every 15 seconds ([0034](0034-central-schema-consolidation.md)), and since 2027-01-01 every minute whatever they read. Each is a sample of that moment, so a line has one point a minute.
- The worker and the hub have no metrics of their own; Central says when the worker stops.
- No Node answers Prometheus itself.
