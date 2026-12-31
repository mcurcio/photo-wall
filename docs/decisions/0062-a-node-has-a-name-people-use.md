<!-- page-kind: decision -->
# 0062 — A Node has a name people use

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** built for the owner's review; merging accepts it. **Layer:** domain rule (what a Node is called), with one field and one write. **Builds on:** [0010](0010-github-release-sourcing.md) (a version per Node), [0038](0038-the-node-api-and-what-each-view-shows.md) (what each view shows of a Node), [0053](0053-a-version-that-does-not-come-up-goes-back.md) (a version that goes back).

**Decision owner:** the owner, 2026-12-31: "I hate the UI message “install on node <arbitrary id>” given that nodes should have human readable names. And the upgrade notices and buttons should also be accessible when I’m looking at a particular node hardware page". Every rule and word below is the agent's reading of that, and can be changed.

## The problem

A Node could not be named. Every view called it "Node 28d0c1", the last six characters of its serial, which says nothing about where it hangs. Its own page said which release it would start next, and sent the person to Releases to install one.

## Decision

**A Node is called by the first of these it has:**

1. the name a person gave it on its page ("Mantel Pi");
2. the Frames it feeds, in the order of its ports ("Fireplace Node", "Hall and Stairs Node");
3. its serial ("Node 28d0c1"), for a Node that feeds none.

So most Nodes read well with nothing to do. A name has 1 to 60 characters. Saving an empty name takes the name back.

**Two Nodes in use are never called the same**, ignoring case. A name another Node is called by is refused. A Frame connected or renamed later can still make two equal ("Hall Node" given to one, and Frame Hall connected to another); then the Node nobody named says its whole serial too ("Hall Node (1000000028d0c1)"). A retired Node frees its name.

**Its page offers the upgrade.** When a release newer than the one the Node starts next is ready, the page says "v0.62.0 is available." with **Install v0.62.0…** beside Reboot. It opens the same confirmation as Releases and sends the same request, for that Node alone. The page also says an Install's progress, and that a release did not come up and why, whether or not the Node is online. Nothing is offered while no newer release is ready, or while the Node is not online. A release the Node went back from is not offered there again; Releases can still install it.

**Retire asks for the name.** The person types what the Node is called, where they typed six characters of the serial.

### Where it lives

| Part | Home |
|---|---|
| The rule, and every Node's name | `central/fleet/node_names.py`; every view serves its answer and the console makes no name of its own |
| The given name | `devices.name`, `named_at`, `named_by` (migration 161), written only by `Registry.name_node` (`PUT /v1/operator/node/devices/{id}/name`) |
| What a Node's page offers | `nodeUpdate` (`domain/releases/model.ts`) |
| The one Install confirmation and send | `InstallDialog` (`domain/releases/install-dialog.tsx`), `sendInstall` (`releases.js`) |

## What it costs, and what it leaves

- **A Node nobody named changes its name** when its Frame is renamed or moves. A given name does not.
- **The metrics' `node` label follows the name**, so a renamed Node starts a new series; `serial` stays the same.
- **Home Assistant** still names a Node's device from its serial. Central now tells it the real name, so the integration can use it in a change of its own.
- **The page a Node serves about itself** ([0055](0055-a-page-on-each-pi.md)) still shows the name from its serial: a Node is not told its name.

## Alternatives not taken

- **Ask for a name when a Node first starts.** One more step before the first photo, for something its Frame already answers.
- **Store "Fireplace Node" once, when it is connected.** It would go stale when the Frame is renamed or the Node moves.
