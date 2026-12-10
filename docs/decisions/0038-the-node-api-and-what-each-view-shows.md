<!-- page-kind: decision -->
# 0038 — The Node's API, and what each view shows

**Date:** 2026-12-10 · **Page kind:** decision · **Status:** proposed, not built; N3 and N4 open. **Builds on:** [0037](0037-each-layer-states-itself.md), [0036](0036-home-frame-status-and-wall-actions.md), [0017](0017-node-redesign-r3.md).

**Where am I:** [Domain](0037-each-layer-states-itself.md) (answered) › **System** › Service (skipped: one Central) › Module › Interfaces › Implementation.

**Your words, 2026-12-10, guidance:** "correct -- each layer has state, reported by the NATS system. the UI should note each layer state _where is matters_. If I am looking at Frames, then I dont need to know if the node or player is online, because I only care about whether the Frame is available."

| You are asked, for general guidance | Recommended | Its cost |
|---|---|---|
| [N3](#when-something-is-wrong-with-a-frame): should Frame views also show the cause and the fix? | no: the Frame's word, and one link to the cause | one more press to reach a fix |
| [N4](#how-much-to-build): how much should be built? | the full version | about 79–111 hours of agent work; the smallest is 53–76 |

## The whole thing in one picture

```
  ON EACH NODE                      IN CENTRAL                 ON YOUR SCREEN

  Node       "Healthy"       ─┐                                Hardware pages:
  Player     "Running"        │     keeps a copy of    ─────▶  every layer, side by side
  HDMI 1     "Connected"      ├──▶  what each layer says
    Display  "On"             │           │                    Frame views:
  HDMI 2     "Disconnected"  ─┤           ▼                    one word per Frame,
                              │     judges each Frame  ─────▶  "Kitchen: Showing"
                              │
                              └─────────────────────────────▶  Home Assistant:
                                    straight from the Node     one device per Node

  ◀── Central asks:    Reboot the Node · Restart the Player
  ◀── Central sends:   what it wants on each port, as today
```

| Today | After |
|---|---|
| Central and the browser each work out how a Node is doing | the Node says it; everyone else repeats it |
| Restart ends when a photo shows, so it fails with the HDMI cable out | it ends when the Player is running |
| A Player started with no screen connected never draws | it draws once a screen is connected |
| A hot Node turns its Frames to Needs a look | they keep reading Showing; the Hardware menu entry says "1 needs you" |

**Requirements** ([U1 and U6](../requirements.md#failure-visibility-and-recovery), yours): the card on a dark screen works with Central away and the Node's own bus stopped; the console names each cause, its source and its time. **One gap against U1** ("the console shows it at once"): some screens drop the HDMI signal when switched off, which looks like a pulled cable. For a screen the Node has seen do that, a cable pulled at night shows only on the Node's page ("Disconnected; this screen also does this when off") until the Frame is next due on. For any other, the Frame reads Needs a look at once.

## What you would see

| View | It shows | It stops showing |
|---|---|---|
| **Home** (Wall and Show now: the word alone) | one row per Frame; the house word; one card for a trouble of the whole house (Central, the photo library, a room light), as today | Pi and photo app messages, Restart, Reboot † |
| **A Frame's page** | its word, what plays and why; on its setting tabs, whether each setting took | its Pi's health and last contact. "Fed by Node 3f2a9c · HDMI 1" stays, as a link |
| **Hardware** | each Node's state, and any layer at fault on it; **Central's own state**, which has no page today | Frame states |
| **A Node's page** | every layer, each with its state and its fix | Frame states; the names stay, as links |
| **Releases, Update the wall** | each Node's version and progress; the next Node waits until this one's Frames are as available as before | readiness messages |
| **The card on a dark screen** | its cause, as today | — |

† Only if N3 is "the word and a link".

### When something is wrong with a Frame

```
  FRAME                            NODE 3f2a9c         ● Online          FRAME
  Kitchen                          Node       ● Healthy                  Kitchen
  ■ Not showing since 21:04  ───▶  Player     ■ Not responding    ───▶   ● Showing
  [Find the cause]                            [Restart Player]
                                   HDMI 1     ● Connected
                                     Display  ● On
```

**Find the cause** (a new term: this link) opens the page of whatever is at fault: a Node's layer, Central, a Scene's Photo source, the photo library, or House › Lights. It stands beside Not showing, Can't tell and Needs a look; when nobody knows the cause, the Frame says "cause not known" instead. Getting ready keeps its progress, "12 of 40 photos". Showing and Resting need nothing.

**N3 · general guidance. When something is wrong with a Frame, should Home and the Frame's page show only its word and a link to the cause, or the cause and its fix as well?** Home shows both today, as you accepted on 2026-11-22 ([0036](0036-home-frame-status-and-wall-actions.md)). Your answer sets those two views only.

| | Gives | Costs | You would see |
|---|---|---|---|
| **The word and a link** (recommended) | Frame views stay about Frames; the fix sits beside every Frame it darkens | one more press | "Kitchen: Not showing since 21:04 · Find the cause" |
| The word, with cause and fix folded under it | the fix without leaving the page | hardware words return, one tap down | the same, and "Details" opens "The Player is not responding · Restart Player" |
| Cause and fix in view, as today | the fix in one press | goes against your example, as I read it | "Kitchen: Not showing. The Player is not responding · Restart Player" |

## The Node's API, by layer

Each layer states [the words 0037 lists](0037-each-layer-states-itself.md#the-layers), kept on the Node's own bus, so a reader that starts late or comes back reads the current one.

**When something fails:** a Node out of reach reads Offline, and its layers Can't tell. When a part of the Node's software stops, the Node marks only what that part spoke for as Can't tell. A Node that fails before its bus starts can say nothing: it reads Offline, and only its own screen says more.

<details><summary>For reviewers: design rules, canonical shape, the Player's states, and the API as a table and a TypeScript sketch</summary>

| Layer | It states | It can be asked |
|---|---|---|
| **Node** | serial, kind, version, which boot; healthy, or what is wrong; which step of its start it is on, or failed at | Reboot |
| **Player** | Starting up (its download included), Running, Not responding or Stopped; version, which run | Restart |
| **HDMI port** | Connected or Disconnected; why nothing is drawn on it | — |
| **Display** | On, Off, On another input or Not responding, and when it last answered; maker, model, serial | — |
| **Frame** | nothing: Central judges it, from all of the above and what the Player says it draws | as today |

**Design rules (choices, not requirements)**

1. **A state is complete when read.** One program on the Node writes each state. When that program stops, for any reason, the Node overwrites its states with Can't tell. No reader joins two states to learn one.
2. **Every reader uses one reading rule,** in `contracts` and generated into Galleria: Node not reached, or state not written yet: Can't tell; else the word as stated.
3. **An ask ends on [its own layer's state](0037-each-layer-states-itself.md#when-an-ask-ends).**

**Earlier boots, handled once.** The Node's bus is in memory and starts empty at each start, so a reader at the Node never meets an old value. Central drops its copy of a Node's states when that bus starts anew, and counts the Node as reached only after its first read since. This is the one place that compares.

**Canonical shape**

- **Domain:** [0037](0037-each-layer-states-itself.md)'s layers. Central joins them on Hardware as one more thing that states itself. [0036](0036-home-frame-status-and-wall-actions.md) is amended: a Node's own health no longer changes a Frame's word; and, if N3 is "the word and a link", hardware causes and fixes leave Frame views.
- **Patterns:** a last word left for readers when the writer dies ([MQTT will message](https://docs.oasis-open.org/mqtt/mqtt/v5.0/mqtt-v5.0.html), here by a [systemd stop step](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html#ExecStopPost=)); a boot identity ([Kubernetes nodes](https://kubernetes.io/docs/reference/node/node-status/)); an ask that names what it ends ([compare-and-swap](https://en.wikipedia.org/wiki/Compare-and-swap)).
- **Rejected: one document per Node,** put together by its health program. It saves about 5 hours, keeps each truth twice, and silences every layer when that one program stops.

**The Frame's six words (my reading of "available").** Showing and Resting are available; Needs a look is, with a problem; Getting ready is not yet; Not showing and Can't tell are not.

**The Player's states.** The card on the screen follows the same statement, so the two never disagree.

| To | When |
|---|---|
| Starting up | the Node boots, or a Restart has stopped the old run |
| Running | the new run first answers, screen or no screen |
| Not responding | a run has not answered for the allowed time. It stays so until a new run starts, even if the old one answers again: today's rule, kept |
| Stopped | the run ended, could not start, or its software could not be prepared |
| Can't tell | the program that starts it has stopped |

```ts
type BootId = string;             // one start of the Node: equal or different, never ordered
type RunId = string;              // one start of the Player

// Names: nodeName(serial) in contracts is the one naming rule. Central needs it before a Node can speak.

interface NodeState {
  serial: string;
  kind: string;                   // "Raspberry Pi 5"
  version: string;
  boot: BootId;
  start: StartStep;
  wrong: NodeFault[] | "cant_tell"; // empty: healthy
}

interface StartStep {
  step: "handoff" | "storage" | "prepare_player" | "done";
  failed: { reason: string; neededBytes: number | null; roomBytes: number | null } | null;
}

type NodeFault =
  | "too_hot"
  | "low_power"
  | "storage_low"
  | "clock_not_set"
  | "start_failed"                // `start` says which step, and its numbers
  | "part_stopped";               // a part of the Node's software is down

interface PlayerState {
  state: "starting_up" | "running" | "not_responding" | "stopped" | "cant_tell";
  run: RunId | null;              // null: no run
  version: string;
  notes: PlayerNote[];
  lastRestart: LastRestart | null;
}

type PlayerNote =
  | "low_on_open_files"
  | "no_graphics_processor"
  | "cannot_draw";                // it runs, with a screen, and could not start drawing

interface LastRestart {
  requestId: string;
  step: "stopped" | "started" | "could_not_stop" | "could_not_start";
  newRun: RunId | null;
}

interface PortState {             // one per port
  connection: "connected" | "disconnected" | "cant_tell";
  dropsSignalWhenOff: boolean;    // seen: the signal dropped as the Node switched this screen off
  pictureSize: [number, number] | null;
}

type PortPicture =                // one per port, from the program that draws the card
  | { is: "drawn" }
  | { is: "not_judged"; why: "disconnected" | "off_on_purpose" | "too_early" }
  | { is: "dark"; reason: DarkReason }
  | { is: "cant_tell" };

type DarkReason =                 // the port's own reasons only; a Player fault is never repeated here
  | "no_frame_placed"
  | "not_handed_over"             // the screen's program has not heard of a Player
  | "no_plan"
  | "no_time"
  | "photo_not_arrived"
  | "photo_cannot_be_drawn"
  | "waiting_to_start"
  | "no_photo_for_it"
  | "nothing_drawn";              // no reason of the port's own: the Player's state says it
// The card shows the Player's fault first, then the port's reason. Choosing is the card's job, on the Node.

interface DisplayState {          // one per port
  state: "on" | "off" | "another_input" | "not_responding" | "cant_tell";
  lastAnswered: string | null;    // the Node's clock: shown, never compared
  identity: DisplayIdentity | null;       // contracts/node_output.py, unchanged
  lastPowerChange: PowerResult | null;    // contracts/node_output.py, unchanged
}

// Given to Central only. The console goes through Central; Home Assistant only reads states.
// Order of judging: a requestId seen on this boot answers "already_done"; then a boot or run that
// is no longer the current one answers "already_done"; only then is the ask carried out.
// So the same ask delivered twice never starts a stopped Player twice.
interface NodeAsks {
  reboot(ask: { requestId: string; boot: BootId; reason: string }):
    | "accepted"
    | "already_done"
    | { refused: "already_rebooting" | "reboot_not_possible" };

  restartPlayer(ask: { requestId: string; boot: BootId; run: RunId | null }):
    | "accepted"
    | "already_done"
    | { refused: "another_in_progress" | "player_not_prepared" };
}
// No answer is Central's outcome, not the Node's: "The Node did not answer". Central does not repeat the ask.
```

An Install stays Central's record of the wanted version, plus a Reboot.

</details>

## How much to build

**N4 · general guidance. How much should be built: the full version, where each Node states its own layers, or a smaller one, where Central keeps putting them together for now?** "C" had not been sized when you picked it. Every row includes the new views and the Player that draws once a screen is connected.

| | Gives | Costs | You would see | Agent hours |
|---|---|---|---|---|
| **Full: each Node states its own layers** (recommended) | what you asked for in Q3; one judge per layer | every Node, Central, the console and Home Assistant change together | everything on this page | 79–111 |
| Full, and the Node asks each screen now and then whether it is on | a screen switched off by its own button is noticed | the design's only timer, against "It's all event driven", because many screens announce nothing; a bench test first | its Frame turns to Not showing within minutes; without this it stays Showing until the next power change, as today | 5–6 more |
| Smallest: Central puts the layers together from what Nodes say today | the least work | Central stays the judge, against "Central is a mere consumer of them" | Restart ends "Started", not "Running"; a frozen Player goes unseen while its cable is out; Home Assistant has no layers while Central is down | 53–76 |

Hours are estimates, not measurements; the full version is about 37–52 elapsed in two lanes, as one delivery.

**First slice: pull the HDMI cable, press Restart Player, and it ends "Running"** on the Node's page and in Home Assistant. **Plug the cable back in, and the Frame shows with no second restart.** It also proves the riskiest part, that no reader is told something stale: a reboot never shows the last boot's "Running", and when the program that starts the Player dies, only the Player reads Can't tell.

<details><summary>Build order, and which hours the smallest version drops</summary>

| # | Step, all in one delivery | Your goal it delivers | Full | Smallest |
|---|---|---|---|---|
| 1 | **First slice:** the Player's state and Restart, the Node's boot, the reading rule, read by Central and Home Assistant | a restart ends when the Player comes back | 13–18 | 5–7 |
| 2 | Also in the first slice: the Player draws when a screen appears after it started | never dark by failure | 6–9 | 6–9 |
| 3 | The Node's health, its start and what failed in it; Reboot, Install | a reboot ends when the hardware comes online | 11–14 | 4–6 |
| 4 | Central's records: ports and Frames hang off the Node (beside 3) | Hardware and Player no longer equated | 12–16 | 12–16 |
| 5 | HDMI port and Display apart | a cable out and a silent Display read differently | 9–14 | 3–5 |
| 6 | Hardware pages, Central's own state, "1 needs you", Home Assistant, the words | each layer's state where it matters | 10–14 | 8–11 |
| 7 | Frame views, Find the cause, Update the wall | Frames say only whether they are available | 10–15 | 10–15 |
| 8 | Delete the old judges; docs, review, the test Node | Central a mere consumer | 8–11 | 5–7 |
| | **Total** | | **79–111** | **53–76** |

</details>

## Costs and deferrals

- **The day it ships,** an old Node refuses the new Reboot. The order to try: new version on every Node from today's Central, then update Central. It is untested: if it fails, each Node must be given the new version, then switched off and on by hand.
- **A part of the Node that hangs without stopping** keeps its last word until it is restarted.
- **"1 needs you"** (on a phone, on More and inside it) is new in the design language.
- **Deferred:** what to play still reaches the Player on its own connection to Central; naming a Node yourself; other hardware.

**Next, after your answers:** the module layer, starting with the first slice.

---
*History, 2026-12-10: first version, from the system design and the console design; revised after two reviews.*
