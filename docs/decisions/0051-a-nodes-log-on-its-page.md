<!-- page-kind: decision -->
# 0051 — A Node's log on its page

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** built for the owner's review; merging accepts it. **Layer:** module (a new Node program, one more line on the Node's bus, one read in Central and one section on the Node's page). **Builds on:** [0017](0017-node-redesign-r3.md) (the Node's bus and its store lines), [0033](0033-central-write-load.md) (write only on change), [0034](0034-central-schema-consolidation.md) (one `events` log, kept a week), [0038](0038-the-node-api-and-what-each-view-shows.md) (the Node's page). **Delivers:** roadmap [G8](../roadmap.md#7-peace-of-mind).

**Decision owner:** the owner, who asked for the dependability and observability track on 2026-12-31. Every choice below is the agent's, and can be changed.

## The problem

What a Node logs is on the Node, in memory: it takes SSH to read, and a restart erases it. So the one time a log matters most, after a Node restarted by itself, it is gone.

## Decision

A small program on the Node follows its journal and puts chosen lines on the Node's bus. Central already stores every record of every bus line in `events` for a week, so nothing new is stored and there is no migration.

```
journald → journalctl → photo-wall-logs.service → the bus's `logs` line → Central's link → events → the Node's page
```

### Which lines, and how many

| | Choice | Why |
|---|---|---|
| Photo Wall's own units | information and worse | this is what a person looks for |
| Everything else, the kernel included | warnings and worse | the rest is routine |
| A Python line that names its level, a traceback | counts as that level | the journal takes standard error as information, so "Warnings and errors" would otherwise miss them |
| How much | 512 KiB at once, then 1 MiB an hour; information stops at half | a program in a loop cannot fill Central's database, and a warning still gets through |
| What is left out | counted, and shown where it is missing | a log with silent holes misleads |
| When | up to 5 seconds after a line; nothing while the Node is quiet | no periodic writes |

The worst a Node can add to Central's database is about 170 MB in a week. That is a ceiling worked out from the allowance, not a measurement.

### On the Node

- **Its own user, slice and 48 MiB.** The reader can use up nothing but its own share, and under memory pressure it goes first. Nothing on the Node waits for it.
- **The bus's `logs` line:** 2 streams and 1 MiB. The lines then take 11 of the store's 12 MiB and 16 of its 17 streams; **one stream is left** for whatever comes next.
- **While Central is away** the bus holds the newest 1 MiB. Older lines are lost to Central, and the page says so.
- **When the Node or its bus starts again,** what the bus had not passed on yet is gone, and nobody can count it. The page says that lines may be missing there.

### Who may read it

A log can say more than a state does: an address, a file's name. The Node's read-only door asks nobody who they are, so it refuses this one stream. Central's route asks for the same sign-in as the rest of the Node's page. Programs on the Node itself share its bus and could read it; all of them are Photo Wall's own.

Central does not trust a Node to have cleaned its lines: it refuses a record with a control character or an impossible time.

### On the page

**Log** is closed until opened, and nothing is read before that. Lines stand in the order they reached Central, grouped by the Node's starts; the time shown is the Node's own clock, which can be wrong until it has set it, so lines are never sorted by it.

## Not chosen

| Alternative | Why not |
|---|---|
| Ship the journals to Loki or another log store | Photo Wall must work without one. It can be added beside this |
| `systemd-journal-upload` | It needs a receiver, a second way in to Central and its own credentials; the bus is already there and authenticated |
| Keep the journal on the Node's disk | The Nodes have none |
| A table of log lines | One row a line, at many times the writes, to search faster than a person needs |

## What it costs, and what it leaves out

- 48 MiB less room for content on each Node.
- A search reads up to 500 batches at a time, so a rare word can take a few presses of Show older.
- **At least once.** The reader remembers how far the bus has its lines, so after a restart of the reader a line may show twice; none is lost without being counted.
- No log level setting and no debug bundle (setting #124).
- The log of a Node that never reached its bus is still only on that Node.
