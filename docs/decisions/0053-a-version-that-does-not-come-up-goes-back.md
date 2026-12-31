<!-- page-kind: decision -->
# 0053 — A version that does not come up goes back

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** built for the owner's review; merging accepts it. **Layer:** domain rule (a Node's version) with one adapter. **Builds on:** [0010](0010-github-release-sourcing.md) (a version per Node), [0038](0038-the-node-api-and-what-each-view-shows.md) (what a Node says of itself), [0050](0050-tell-a-person-when-something-stays-wrong.md) (who is told).

**Decision owner:** the owner, who asked for the dependability track on 2026-12-31; [the roadmap's step 7](../roadmap.md#7-peace-of-mind) names safe upgrades. Every number and word below is the agent's, and can be changed.

**It narrows one earlier rule.** [0010](0010-github-release-sourcing.md) says a Node's version changes only by Install or Update the wall. It may now also change back, by itself, to the last version that Node ran well on.

## The problem

A Node has no disk: it starts whatever version Central offers it, every time. When a release does not come up on a Node, Central keeps offering that same release. The Frames stay dark, and switching the Node off and on changes nothing, until somebody opens Releases and chooses an older version. Update the wall stops at such a Node, but does not repair it.

## Decision

Central remembers, for each Node, the last version it **ran well on**: the Node said it was on that version and its Player ran for 1 minute without a break, able to draw. A newer choice is on approval until the Node has run well on it too.

A Node that does not come up goes back in one of two ways, by who can tell.

| | A Node Central hears | A Node that keeps starting |
|---|---|---|
| Who decides | the watch, from what the Node says while it says it is on the new version | the next boot request |
| When | its Player is stopped, not responding, not known or unable to draw for 3 minutes; or still starting after 30 | it started twice on the version and never ran well |
| Then | Central chooses the last good version and restarts the Node onto it, by an Install's own steps | Central offers it the last good version at that start |

**A person is told**: on Releases and on Update the wall's row for the Node (which version, why, and what it is on now), and for a day as a problem on the notification channels ([0050](0050-tell-a-person-when-something-stays-wrong.md)).

It covers every way a version is chosen: Install, Update the wall, Home Assistant. It happens once for each choice, because the version it goes back to is one that ran well. A person can choose the failed version again. The failed version is never kept as the Node's previous one, so Undo cannot offer it.

### What never sends a Node back

- **A dark Frame while the Player runs and can draw.** Photos, a cable or a Display cause that, and an older version would not help.
- **A Node that is not heard.** A lost network, a power cut and a slow start all look like that from Central. Nothing changes until the Node asks to start again.
- **A slow start.** The Node allows itself 20 minutes to prepare its Player; 30 is longer than that.
- **A start while Central is still downloading the release.** It is not counted, nor is any before it.
- **A boot request in the name of a Node Central hears running.** A boot request proves nobody, so it is not counted, nor is any before it.
- **Somebody at work on it.** While a reboot, a restart or an Install is under way nothing is judged, and the time starts again after it.
- **Time Central did not watch.** The minutes are counted by the running Central alone, from nothing after a restart or a gap.
- **No earlier version it ran well on.** A new Node has nothing to go back to.

### Where it lives

| Part | Home |
|---|---|
| The rule, pure | `central/fleet/version_proof.py` |
| The facts and every write | `devices.proven_deployment_id` and `went_back_*` (migration 151), written only by `central/infra/player_versions.py`, as every version is |
| The watch | the scheduler's `versions` step (`central/infra/version_watch.py`): one small question at each of the scheduler's ticks (at most every 15 seconds) while every Node's version is proven, and the fleet's look (`fleet_look.py`) only while one is not; while a Node is being judged it has the scheduler tick every 15 seconds |
| The files | the last good version joins what Central keeps ([0010](0010-github-release-sourcing.md)) |

## Prior art

Android's A/B updates, Mender and RAUC mark a new system as good only after it has run well, and boot the old one after a few tries otherwise. They keep the mark and the count on the device, because the choice is made there. Here Central makes the choice at every start, so Central keeps both. The Node needs no change, and releases already out are covered.

## Not chosen

- **Ten minutes, then go back** (this record's first draft). A design review showed that it restarts a healthy Node in the middle of a slow first download, and changes the version under a Node that comes up in the eleventh.
- **Go back when a Frame does not show.** It would undo good releases for a photo library that is down.
- **Ask a person first.** The Player is down meanwhile, so the restart costs nothing that still works.
- **A setting to turn it off.** Nobody has asked for one.

## What it costs, and what it does not cover

- A Node switched off and on twice within a minute or two of an update goes back too. It says so, and Install puts the version on again.
- A Node that restarts itself twice because it cannot download its system goes back too, though the network may be at fault.
- A Node that is switched off can be named in boot requests by anyone on the network who knows its serial. Three of them put it back to its last good version, and a person is told. They cannot choose a version, and a Node that is running is safe from it.
- A release from before [0038](0038-the-node-api-and-what-each-view-shows.md) cannot say how it is, so it is never known to run well: put one on, and the third start goes back.
- While Central cannot hear Nodes at all (its worker or the hub is down), none can be known to run well, so a third start goes back.
- A Node that hangs without restarting, and is not heard, waits for a person to switch it off and on, twice.
- A Node that is linked but whose words never arrive reads "can't tell" and is not judged.
- A fault that shows only after the first good minute (a slow leak, a crash at night) does not send it back.
- During Update the wall, Nodes still waiting keep the new version chosen. The update pauses; each of them is guarded the same way if it restarts.
- Not covered: the boot files Central serves before a Node's version (its kernel among them), and Central's own upgrade, whose database changes go one way ([roadmap G11](../roadmap.md)).
