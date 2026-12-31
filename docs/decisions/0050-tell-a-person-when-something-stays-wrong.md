<!-- page-kind: decision -->
# 0050 — Tell a person when something stays wrong

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** built for the owner's review; merging accepts it. **Layer:** module (a new pure context, `central/problems`, its store, its loop and Settings › Notifications). **Builds on:** [0036](0036-home-frame-status-and-wall-actions.md) (a Frame's word), [0038](0038-the-node-api-and-what-each-view-shows.md) (what needs a person), [0033](0033-central-write-load.md) (write only on change), [0020](0020-immich-key-in-central-database.md) (a write-only secret). **Delivers:** roadmap [G9](../roadmap.md#7-peace-of-mind), settings #131, #132 and #134.

**Decision owner:** the owner. They asked for the dependability and observability track on 2026-12-31. Every choice below is the agent's, and can be changed.

## The problem

Photo Wall already knows when something needs a person: a Node states that it is too hot, a Frame reads Not showing, Central's background work has stopped. It says so only on pages somebody has to open. On one day in December 2026 a Node stated `too_hot` for most of eight hours, its GPU slowed down, and nobody was told.

## Decision

A **problem** is one thing that needs a person, from when Central first saw it until it was over. Central keeps each one, and sends a message about it once it has lasted.

### What counts

Nothing is judged a second time. Three verdicts that already have a home are read:

| Source | A problem when | Read from |
|---|---|---|
| A Node, its Player, ports and Displays | the need is an `alarm` | `central/fleet/needs_you.py` |
| Central | the fault is an `alarm` | `central/fleet/central_layer.py` |
| A Frame ("no picture") | its word is Not showing or Can't tell, or it is still getting ready with nothing under way that explains it | the kept `frame_status` rows, while the scheduler's `status` step keeps them |

A `notice` (it works, and wants a look) is never a problem here. A Frame's problem is timed like any other, and is not *told* while an alarm of the very part its cause names (its Node, its Player, its port, or Central naming the Frame) says why: one cause, one message. A hot Node does not explain a photo that never arrived, so then both are told.

**This is wider than the roadmap's G9 row**, "told when a Frame stays Not showing, and not otherwise". A hot Node still shows photos, so that rule would have stayed silent on the day above.

### Not wrong is three answers

What is not seen wrong gets a verdict, and only the first may end a problem somebody was told of:

| Verdict | When | What it does |
|---|---|---|
| clear | it is known, and it is not wrong | counts towards the end |
| not known | the Node is not heard, a reboot, restart or install is under way, the display is off on purpose, the Frame is Resting, Central is starting | neither starts nor ends anything |
| gone | retired, removed, no longer placed, being set up | closes the problem without a message |

### When it starts, ends and is told

| Rule | Value | Why |
|---|---|---|
| Told after it has lasted | 15 minutes, a setting (#132) | the roadmap's figure |
| A gap before it was told that does not restart the clock | 2 minutes | a Node at the edge of too hot is healthy for seconds at a time; a longer gap healed itself |
| Over, once it was told | 30 unbroken minutes of clear | on that day the longest healthy gap was 17 minutes: one message instead of five |
| Quiet | the house's Night off window, a setting, on by default (#134); both kinds of message wait | whichever Frames follow it: quiet is the house's |
| Say when it is over | a setting, on by default | |
| Nobody looked (Central was down, or its looks failed for over 3 minutes) | an untold problem's clock starts again; an end starts counting again | no time is counted that nobody saw |

A problem is told once. There is no reminder. The daily digest of the design's settings list (#133) is left out: it waits for someone to miss it.

### Who watches

A loop of its own in the web process, once a minute, with its own part in `/healthz` (`problems`). It is not a step of the scheduler and not a job of the worker, because both are among the things it reports. It measures how long something has lasted, so it needs a clock and not an event; a minute is precise enough for 15. A look writes only when a problem changes ([0033](0033-central-write-load.md)).

A scheduler step `status` that fails is now an alarm of Central's own: while it fails no Frame's word can be trusted, and nothing else would say so.

### Where messages go

| Channel | What is sent |
|---|---|
| Discord | the text, to a channel's webhook address, with mentions switched off |
| ntfy | the text, to a topic's address: a push message on a phone |
| Webhook | JSON (`kind`, `title`, `text`, `link`): Home Assistant's webhook trigger, or anything else |

Email is left out: it needs a mail account, and ntfy or Discord reaches a phone without one.

- **The address is a secret** (a Discord webhook's address is its password). It is written and never read back: the page shows its host, and no answer, log line or error carries more. As with Immich's key ([0020](0020-immich-key-in-central-database.md)), a database backup holds it.
- **A message survives a restart.** It is a row before it is sent (a transactional outbox). A failed send is tried again after 30 seconds, 2 minutes, 10 minutes, then hourly, and given up after 24 hours.
- **At least once.** If Central stops between sending and recording it, the message is sent twice. The other choice is sometimes not at all.
- **No late alarm.** "Over" goes only to a channel whose first message arrived or may have; where it never got through, it is dropped and neither is sent.
- With no channel on, a problem stays untold, so the first channel added hears of what is still wrong. A channel added later does not hear of what was already told.
- **One message at a time to each channel, the channels at once**, so one that does not answer holds up neither the others nor the watch.
- An address may be any http or https one, on the home network too (Home Assistant is there), so an administrator can make Central send a POST to anything it can reach. They learn only the status number.
- A redirect is not followed, a send has 10 seconds in all, and what the far end answers is kept only as its status number.
- A message links to the console when the deployment sets `PHOTO_WALL_CONSOLE_URL`; Central cannot know its own public address.

## What is stored

Migration `150_problems.sql`, one repository (`central/infra/problem_store.py`):

| Table | One row per | Kept |
|---|---|---|
| `problems` | problem: its key (layer, subject, part, code), its words, when it began, went away, was told and ended. At most one open row per key (a partial unique index) | 90 days after it ended |
| `notification_channels` | channel, with who added and last changed it | until removed |
| `problem_messages` | message to one channel: its words, tries, next try, sent or given up, last status | with its problem and channel |

The three settings are one document in `singletons` (`notifications`).

## Alternatives considered

| Alternative | Why not |
|---|---|
| Export metrics and let Prometheus and Alertmanager tell | Every rule about what needs a person would be written again as a query, and Photo Wall on its own would tell nobody. Metrics serve what Central cannot say of itself |
| Let Home Assistant tell, from the entities it already has | Needs Home Assistant, and each house writes its own automations. The webhook serves a house that wants that |
| A step of the scheduler | A stopped scheduler could not be reported |
| Apprise (one library for a hundred services) | A large dependency for three POST requests; the port (`MessageSender`) lets one be added |

## Costs

- **It cannot report its own death.** Central being down, or its database gone, has to be noticed from outside. Nothing here does that.
- A Node that is hot for 12 minutes and cool for 4, over and over, is never told of: each spell heals before 15 minutes.
- A Node that is hot every day sends a message every day until it is cooled. There is no way to silence one problem and keep the rest.
- About a dozen database statements a minute.
- The words of each problem live in Central (`central/fleet/problem_words.py`), beside the console's own words for the same needs. A test fails when an alarm has no words.
- Times are the database's clock. Two copies of Central's web process would each watch and could each send; one runs today.
