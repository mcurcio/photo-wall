<!-- page-kind: decision -->
# 0060 — Picture settings live on the Pi

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** proposed; built in the same pull request, not yet run on a Pi. Merging it accepts it. **Layer:** system (where a display's picture is kept, and who decides what a port shows) and its modules. **Builds on:** [0059](0059-night-off-runs-on-the-pi.md) (the same shape, for Night off), [0022](0022-picture-hardware-and-software-apart.md), [0048](0048-setup-by-eye.md). **Changes:** 0022's rule that the picture document alone says what a port shows.

**Decision owner:** the owner.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "Yes to all", to: picture settings and Night off live on the Pi and Central changes them there; whatever boots a Pi keeps its setup while it is off, or its own drive if it has one | owner, 2026-12-31 | guidance |
| "Nodes should be generally self-contained … and Central is merely an optional aggregation and coordination tool." | owner, 2026-12-24 | guidance |

## What a person sees

| | Before | Now |
|---|---|---|
| Central goes away while someone is trying a change | the display stays at the half-made change until Central is back | within 3 minutes the display goes back to its kept picture, its own settings included |
| Central is away when "Just for now" ends | the picture stays brighter or warmer | it ends on time |
| Two displays swap ports on one Pi while Central is away | each shows the other's picture | each keeps its own |
| Picture settings are copied to a Frame whose Pi is off | "Copied" | "Copied", and that Central can't reach that Frame's Node, which takes them when it is back |

## Decision

**The Pi keeps each display's picture and decides what the port shows. Central changes the picture there.**

One value, the **kept pictures** ([`contracts/node_kept_pictures.py`](../../contracts/node_kept_pictures.py)), holds for each port the display on it, its kept picture, the "Just for now" on it and its end, and whether a change is being tried. It rides the `display` line under the key `pictures`, both ways: what Central asks, and what the Pi keeps. As with the power setup, it is the whole value every time, with no change numbers.

The picture document of each port stays. It carries what passes: the change being tried, the one-time instruction that puts a display back after Revert, and the test pattern.

```mermaid
flowchart LR
    C["Central: Done, Copy, Just for now"] -- "kept pictures (asked)" --> K["Kept on the Pi"]
    K -- "kept pictures (kept)" --> C
    C -- "picture document: a change being tried, test pattern" --> S
    K --> S["What the port shows"]
    S --> D["Display and Player"]
```

| What the port shows | When |
|---|---|
| the picture document | a change is being tried, and Central has said so within the last 3 minutes |
| the display's kept picture, under "Just for now" until it ends | otherwise |
| the picture document | nothing is kept for the display there |

| Rule | Home |
|---|---|
| What a port shows, "Just for now", and when two are the same | `rules/kept_pictures.py`, run by Central and the Pi |
| Whether a change is still being tried, and what to put back after it | `appliance/display_host/tried.py` |
| When the Pi acts, and what it writes to the display | `appliance/display_host/picture.py`, as before |
| What each display is to keep | `central/infra/kept_picture_rows.py` |
| Which Nodes do not have a change | `central/infra/node_reach_store.py`, one rule for Night off and pictures |

**How the Pi knows a change is still being tried.** The console keeps a change alive while its page is open, and Central says so again about once a minute. The Pi counts 3 minutes from the last word, on its own clock. This is the test pattern's rule (0024), and a lease in distributed systems. Then it writes back each display setting the change touched, at the value it read before its first write.

The time of Central's last word and those first values are kept on the Pi for the display they belong to ([`tried.py`](../../appliance/display_host/tried.py)), in the display program's own folder, which outlives that program but not a restart of the Pi. A restart of the display program must not start the 3 minutes again: trying a signal range is what restarts it, so the Pi would try and put back forever. The Pi's report of a value it put back gives the value from before the change, so Central never takes the tried one for the display's own.

**A display is found by what it says it is**, on whichever port it is. Of two that say the same, one takes the other's picture only once the other has left its port. Until the Pi knows which display is on a port, it shows nothing new there: the document may be about another display, and a wrong signal range costs a restart.

**"Just for now" ends by the Pi's clock**, also when no time server keeps it right. A clock that was never set is behind, so the hold then goes on until Central ends it.

## Where a Pi's pictures are kept

As in 0059: in memory on the Pi's own bus, so they outlive a restart of the display program but not of the Pi. Central keeps the copy (the display's stored picture, as before) and sends it when the Pi's bus starts. No table was added and none changed.

## Updating in any order

| Central | Pi | What happens |
|---|---|---|
| new | old | The Pi's bus does not list the key, so Central never sends it. The Pi follows the picture documents, unchanged |
| newer still, with more in the value | new | The Pi cannot read it, says that it keeps none, and follows the picture documents |
| old | new | Nothing arrives; the Pi follows the picture documents |
| new, then back to old | new | The Pi goes on with what it keeps, so changes made in the console do not show. **Restart the Pis after taking Central back** |

## Costs and limits

- **A Pi that starts while Central is away has no pictures**, as before.
- **Two displays that say the same, with only one of them on a Frame:** when that one leaves its port, the other takes its picture. Nothing tells the Pi which of the two it is.
- **It keeps a picture only for a display it has.** One it never saw follows the last document, as before.
- **A person who holds a change open while the Pi is cut off for more than 3 minutes** sees the kept picture, then their change again when the link is back.
- **Two values cross where one did**: about 1 KB for each display when its picture changes, and once a minute while someone is trying a change.
- **Nothing here lets a person change a picture on the Pi's own page.** That needs what two writers need, which the step for Night off's buttons brings.
- NOT measured on a Pi: the display controller's memory.

## Alternatives

| Alternative | Why not |
|---|---|
| Put the kept picture in the picture document | An older Pi refuses a document it does not know, so every Pi would have to update with Central |
| Ask the bus whether Central is linked | The Pi's bus does not say so today, and a link can be up with Central's worker stopped |
| Send no picture document any more | A change being tried would have to travel as something kept, and older Pis would have no picture |

Prior art: a lease that must be renewed (DHCP, Kubernetes' node leases), and Kubernetes' desired and observed state.
