<!-- page-kind: decision -->
# 0061 — All off, All on and Resume schedule on a Pi's own page

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** proposed; built in the same pull request, not yet run on a Pi. Merging it accepts it. **Layer:** system (a second place where power is changed) and its modules. **Changes:** [0055](0055-a-page-on-each-pi.md) (the page was read-only). **Builds on:** [0059](0059-night-off-runs-on-the-pi.md) (the Pi works its own times out).

**Decision owner:** the owner.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "Anyone on the home network", to: who may press All off and All on on a Pi's own page? The option read: "Like a light switch: no sign-in. Only All off, All on and Resume schedule for that Pi's Frames; other web sites can't press them." | owner, 2026-12-31 | guidance |
| "Nodes should be generally self-contained … and Central is merely an optional aggregation and coordination tool." | owner, 2026-12-24 | guidance |
| "Each Frame's hold ends at its own next change; a Frame with no Night off holds until 07:00 tomorrow" | owner, 2026-10-12 | owner statement, unchanged |

## What a person sees

The page a Pi serves at `http://<its address>/` has a **Power** section: what holds this Pi's Frames on or off and until when, and the buttons **All off**, **All on** and, while something is held, **Resume schedule**. They act at once, with or without Central. Until Central has heard of a press the page says so: "Central has not heard of the last press yet. It counts here meanwhile." With Central there that is gone at the page's next look, 10 seconds at most. A Pi whose Frames are not held alike says each by its HDMI port. When Central is back it is an ordinary hold: the console shows it as set from the Node's own page, and can resume it.

## Decision

**The newest word on each Frame wins, wherever it was said. Central keeps the record.**

```mermaid
sequenceDiagram
    participant W as The Pi's page
    participant D as Display Host on the Pi
    participant C as Central
    W->>D: hold off
    D->>D: keep the press, lay it over Central's setup, switch the displays
    D-->>W: taken
    D-)C: the press, stated until Central has it
    Note over C: per Frame: is it newer than the last word here?
    C-)D: the power setup, with the outcome in it
    C-)D: "that press is taken"
    D->>D: drop the press: Central's setup stands
```

| Rule | Home |
|---|---|
| What a press is, on the wire | [`contracts/node_press.py`](../../contracts/node_press.py) |
| What a press does to the setup, and when its hold ends | `rules/power_press.py`, with the hold rule Central uses (`rules/power_timetable.py` `hold_end`) |
| When the Pi takes a press, keeps it and drops it | `appliance/display_host/presses.py` |
| Which word wins, said here or on a Pi | `central/infra/power_store.py` `_say_in`, which every command asks before it changes a hold |
| Who may call what on the Pi's bus | `appliance/bus/node-bus.conf`, held to `contracts/node_link.py` by a test |

**The Pi's press stands in front of Central's setup until Central names it.** Central first puts the outcome in the setup and then names the press, in that order, so the displays do not switch as it goes. A press whose hold has ended still stands: without that, an older hold of Central's would come back.

**Central remembers when each Frame was last spoken for** (`power_said`, migration 170). A hold's own row goes when it ends or is resumed, and a late press must still lose to a Resume made after it. Central also keeps the last press it took from each Node, so one stated twice counts once. Where a hold was pressed is a column of its own (`pressed_on`): the release before refuses a `source` it does not know, and would read no hold at all.

**A new key, `power-press`, beside `power`, both ways.** The setup of 0059 is unchanged, so a Pi of the release before reads it as it did.

| Central | Pi | What happens |
|---|---|---|
| new | old | The Pi's bus does not list the key, so nothing is sent. Its page has no buttons. |
| old | new | Central says nothing of presses, so the Pi takes none and its page has no buttons. |
| new, then back to old | new | The old Central reads a hold pressed on a Pi as one of its own. A press it never heard of stays in front of what it sends: **restart the Pis after taking Central back**, as 0059 says. |
| newer still, with more in what it says of presses | new | The Pi cannot read it, so Central's setup stands alone and the page has no buttons. The Pi goes on stating a press it kept, for Central to take up. |

## When the Pi's clock is not known to be right

- **All off and All on** hold at once and stand until Central hears of them. Central counts them from that moment and works out when they end.
- **Resume schedule** waits until the clock is right or Central takes it up, whichever is first: until then the Pi cannot know what the schedule says now.
- **A clock that runs ahead** gains nothing once Central hears of the press: it counts from then, and Central works out when it ends. One that runs behind can lose to a word said before it.

## Who may press

Anyone who can open the page, as the owner chose. What that comes to:

- **Only these three buttons, only this Pi's Frames.** The page's program signs in to the Pi's bus as a user of its own, `page`, in an account of its own, which may read what the read-only door may, and call one method, `display.method.hold`. The bus server refuses it every other method and every write. The door's user, `reader`, can still only read: its account does not have the method at all, because the answer to a read goes to whatever subject the reader names.
- **No other web site can press for a visitor.** A press must carry the browser's word that it came from this very page (`Origin`); one without it gets 403. The rule that the page answers only to an address or a home name still holds.
- **A press does not stay in the browser's history:** it is a form, answered with the page itself, so going back or refreshing does not press again. It works without script.
- **Someone on the network can press all day.** Each press is a small write to memory, a few records on the Pi's bus, which push older faults out of its history, and an event in Central that is kept for a week. The page's CPU is capped. Nothing limits how often a display is switched but the display's own answer, and unlike the console this asks no sign-in.

## Costs and limits

- **A press outlives the display program, not the Pi.** A Pi that restarts before Central heard of a press forgets it, as it forgets Night off (0059).
- **One Pi's Frames, not the wall.** A room with several Pis needs a press on each. The console's buttons still do every Frame.
- **A hold keeps the end the Pi showed.** If Night off was changed in the console while that Pi was cut off, the hold ends by the Night off the Pi knew when it was pressed, as a hold made in the console keeps its end when Night off changes.
- **The newest press only.** Two presses made while Central is away are one to Central: the last. That is what the wall shows.
- **A Frame moved to another Pi** before Central hears of a press on the first is left alone.
- **Changing "A hold lasts" now wakes every Node,** because a press on a Pi follows it.
- **Plain HTTP,** as 0055 has it. Someone who can change traffic on the home network could press, but may press anyway.
- NOT measured on a Pi: the display controller's memory, and how long a press takes to act.

## Alternatives

| Alternative | Why not |
|---|---|
| The page asks Central | It does nothing when Central is away, which is when the page is used |
| Central's word always wins | A press would be undone the moment Central is back, by a hold pressed days before it |
| Change numbers on the setup | They order one writer's changes, not two writers' that cannot hear each other |
| The Pi keeps a list of every press | Only the last can show on the wall |
| Sign-in on the Pi's page | The owner chose none |

Prior art: a last-writer-wins register, with one keeper that acknowledges; a thermostat turned by hand that tells its app later; the `Origin` check is OWASP's for forms from other sites.
