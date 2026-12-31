<!-- page-kind: decision -->
# 0059 — Night off runs on the Pi

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** proposed; built in the same pull request, not yet run on a Pi. Merging it accepts it. **Layer:** system (who works out a display's on and off times, and where the rule is kept) and its modules. **Changes:** [0021](0021-power-timetable-and-repeating-schedules.md) (Central worked the times out and sent seven days of them). **Builds on:** [0016](0016-central-and-node-relationship.md), [0042](0042-centrals-read-model-and-api-map.md).

**Decision owner:** the owner.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "Yes to all", to: picture settings and Night off live on the Pi and Central changes them there; whatever boots a Pi keeps its setup while it is off, or its own drive if it has one | owner, 2026-12-31 | guidance |
| "Nodes should be generally self-contained … and Central is merely an optional aggregation and coordination tool." | owner, 2026-12-24 | guidance |
| "Each Frame's hold ends at its own next change; a Frame with no Night off holds until 07:00 tomorrow" | owner, 2026-10-12 | owner statement, unchanged |

## What a person sees

| | Before | Now |
|---|---|---|
| Central away for more than 7 days | displays stop switching and stay as they are | Night off goes on, daylight saving and sunset included |
| All off pressed while a Pi is off | the console says it holds every display | it also names the Frames whose Node did not get it, and that the Node takes it when it is back |
| Night off or the house's timezone changed while a Pi is off | the same | the same |

## Decision

**The Pi holds the rule and works out the times. Central changes the rule there.**

One value, the **power setup** ([`contracts/node_power.py`](../../contracts/node_power.py)), holds what a Pi needs: the house's timezone and location, Night off for the Pi's own Frames, and the All off or All on in force on each. It rides the `display` line under the key `power`, both ways: what Central asks, and what the Pi holds. The Pi has a change when the two are equal.

```mermaid
flowchart LR
    C["Central: Night off, holds, the house"] -- "power setup (asked)" --> P["Display Host on the Pi"]
    P -- "power setup (held)" --> C
    R["rules/: one calculator"] -.-> C
    R -.-> P
    P -- "on and off, by its own clock" --> D["Display"]
```

| Rule | Home |
|---|---|
| A time of day becomes a moment (daylight saving, sunrise, crossing midnight) | `rules/house_time.py` |
| What Night off and a hold come to for one Frame | `rules/power_timetable.py` |
| What a Pi is given, what it works out, and when two setups are the same | `rules/power_setup.py` |
| When the Pi acts | `appliance/display_host/output_power.py`, as before |
| Which Nodes do not have a change | `central/infra/node_reach_store.py` |

`rules` is a new top-level package that Central and the Pi both run: pure, with no clock and no I/O. 0021 rejected the rule on the Pi because two evaluators of one rule can disagree. There are two readers now, and still one evaluator.

**The whole setup every time.** It is a level, not a list of edits, so a Pi that missed any number of changes needs only the newest. There are no change numbers, because only Central writes it today. A press on the Pi's own page is a second writer's, and travels beside the setup, not in it ([0061](0061-night-off-buttons-on-the-pis-page.md)).

**What the Pi does with it.** Its own times replace the Output document's. It works them out again when the setup or the Frame on a port changes, once a day, and when its clock is set back. The console's Test stays in the Output document.

**When Central's times are still followed.** The Output document goes on carrying seven days of times, and a Pi follows them in two cases:

- **Its clock is not right yet** (the kernel says no time server keeps it): Central rewrites the document at each on and off time, so the Pi switches with the house. Once those seven days end by its own clock, it goes by its own times.
- **It cannot read the setup** (a newer Central added something, or the zone is one its database lacks): it logs that, states that it holds none, and is served as an older Pi is. So the setup can grow later without every Pi updating first.

## Where a Pi's setup is kept

The Pi keeps it in memory, on its own bus, so it outlives a restart of the display program but not of the Pi. Every Pi today boots from Central over the network, and **Central is what keeps its copy**: it works the setup out from the stored Night off, holds and house, and sends it again when the Pi's bus starts. No table was added: a stored copy would be a second home for the same rule. A Pi with its own drive would keep it there; none exists yet.

## Updating in any order

| Central | Pi | What happens |
|---|---|---|
| new | old | The Pi's bus does not list the key, so Central never sends it. The Pi follows the 7 days in the Output document, which Central still sends. The week page does not name it while it is online. |
| newer still, with more in the setup | new | The Pi cannot read it, so it follows the Output document, as an old Pi does. |
| old | new | No setup arrives; the Pi follows the Output document as before. |
| new, then back to old | new | The Pi goes on with the setup it holds and does not hear of later changes until it restarts. **Restart the Pis after taking Central back.** |

## Costs and limits

- **A Pi that starts while Central is away has no Night off**, as before: it has nowhere of its own to keep one.
- **A wrong clock that the kernel takes for right switches at the wrong time**, as before. One with no time server follows Central while Central is there; alone, it switches at the wrong time.
- **Two copies of the timezone database**: Central's from PyPI, the Pi's from Debian (`tzdata` and `tzdata-legacy`, for older zone names). If a country changes its rules, a Pi follows the new ones with its next release. Each display's times can differ from the console's until then.
- **The base image gains** `python3-astral`, `tzdata` and `tzdata-legacy`. The display controller's memory after start is the same within what we can measure on a cloud machine (about 55 MB, limit 64 MB). NOT measured on a Pi.
- **All off is as fast as before**, but the page learns that a Node took it only at its next read, a few seconds later.

## Alternatives

| Alternative | Why not |
|---|---|
| Send a longer timetable (a year) | It still runs out, and it cannot change on the Pi, which the next steps need |
| Keep each Pi's copy in a table | A second home for one rule, and [0042](0042-centrals-read-model-and-api-map.md) keeps what a Node states out of Postgres |
| Put the setup in the Output document | An older Pi refuses a document it does not know, so every Pi would have to update with Central |

Prior art: a thermostat keeps its own schedule and its app changes it there; Kubernetes' desired and observed state, compared rather than acknowledged.
