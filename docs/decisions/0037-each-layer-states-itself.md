# 0037 — Node, Player, HDMI port, Display and Frame: each layer states itself

**Date:** 2026-12-10 · **Page kind:** decision · **Status:** proposed, not built; Q1 to Q3 answered, N1 and N2 open. **Builds on:** [0017](0017-node-redesign-r3.md) C3, [0036](0036-home-frame-status-and-wall-actions.md).

**Where am I:** **Domain** › System › Service (skipped: one Central) › Module › Interfaces › Implementation.

**You are asked, as the domain's owner, for general guidance:** is the hardware called a Node ([N1](#the-hardwares-name)), and are these the right layers ([N2](#the-layers))?

| Your words, 2026-12-10, all guidance | Taken as |
|---|---|
| **Q1:** "'Pi' is not the name for the hardware, because we will support other deployment targets in addition to the raspberry pi. What should the generic unit of hardware be called? 'Device'? 'Host'? What denotes the physical device behind the Displays?" | a generic name |
| **Q2:** "it depends which layer of the stack was requested to reboot. If the Player is rebooted, then the process ends when the player comes back. If the hardware was requested to reboot, then the reboot ends when the hardware comes online. But the UI should not each process health independently -- a hardware device can be online while the Player software is still offline or starting up. And the Player could be online, but the HDMI is disconnected or the Display is unresponsive. All of the parts should be modeled according to their domain. The main failing of the UI today is that these ideas are muddled and mixed." | an ask ends in its own layer; each layer shown on its own |
| **Q3:** "C. And note that were not exclusively talking about 'Centrals records' because each hardware device has its own NATS and is responsible for its own API. So the distributed fleet of player devices should have the proper domain abstractions within their API, and Central is a mere consumer of them." | the layers live in each Node's API |
| **Chat, earlier:** "The pi itself should be publishing that information over its NATS bus"; "Central/UI should not be falsely equating the Hardware (pi) with the Player (software on the Pi) with the Displays or the Frames."; "the wording should be more precisely attuned to the target layer, while still avoiding internal jargon" | the same cut, in plain words |

## Before and after

| Today | After |
|---|---|
| One box, three names: "Pi 3f2a9c", the photo app id's end, the whole serial | the Node states one name; every reader shows it |
| "Is it back?" judged four ways, one by a time allowance | the Node states which boot it is on |
| Restart app ends when a Frame shows, so it fails with the HDMI cable out | it ends when the Player is running |
| The hardware's health is judged only by Central and the browser; the Node judges only its Player and its dark ports, mixed in one verdict | the Node judges its own health too, each layer apart |
| Central hangs HDMI ports and Bindings off the photo app's record | they belong to the Node |

**Changed since the first draft:** the name; the HDMI port is its own layer; the Node also states its serial and kind (the draft took the serial from Central's record and deferred the kind); Restart no longer waits for a Frame.

**Requirements:** no answer above was called a rule. [U1 and U6](../requirements.md#failure-visibility-and-recovery) (yours, 2026-09-27) hold: never dark by failure; Central says when it last heard and "does not infer a cause". The [Installation model](../requirements.md#installation-model), where "Player" means the box, quotes no owner sentence and is rewritten.

## The hardware's name

| New term | Definition | Why needed; what it replaces |
|---|---|---|
| **Node** (proposed) | one unit of hardware behind the Displays, with its operating system, HDMI ports and NATS bus | Q1; the requirements' "Player", the console's "Pi" |
| **Node name**, **kind** | "Node" and its serial's last six characters; what it is built on | one name for all readers; "Pi 3f2a9c" |
| **Player** | only the photo app on a Node | your words; the console's "photo app" |
| **Boot**, **run** | one start of a Node; one start of its Player | what ends a reboot or restart |

The serial a Node states describes it to readers, ending today's rule that its facts never carry its identity; Central's key for it stays, made from the same serial.

> **N1 · general guidance.** What should the hardware behind the Displays be called, on screen and everywhere else?
>
> | | Gives | Costs | You would see |
> |---|---|---|---|
> | **Node** (recommended) | any hardware; already the project's word for the whole box | jargon by the console's own word list; Kubernetes, where Central may run, has nodes too | "Node 3f2a9c · Raspberry Pi 5" |
> | Device | the plainest; Central's records already use it | Displays, lamps and light meters are devices too | "Device 3f2a9c · Raspberry Pi 5" |
> | Host | any hardware | Central runs on a host too; on the Node's bus it means only the operating system's part | "Host 3f2a9c · Raspberry Pi 5" |
>
> Your answer sets the word in the requirements, the console, the Node's API and Home Assistant. Here it is one find-and-replace; the code's bus and package names keep "Node" either way.

## The layers

```
 NODE 3f2a9c, on its own bus        ──▶  Central: judges each Frame; keeps Frames,
 ┌──────────────────────────────┐        Bindings, the Show and its log
 │ Node      healthy            │   ──▶  Home Assistant: one device per Node
 │ Player    Starting up        │
 │ HDMI 1    Connected          │   ◀──  Central's wishes
 │   Display Samsung 55" · On   │        each port:  Frame, turn, power times, picture, Position
 │ HDMI 2    Disconnected       │        the Player: what to play · the house: room lights
 └──────────────────────────────┘        asks:       Reboot, Restart, Install
```

| | **Node** | **Player** | **HDMI port** | **Display** | **Frame** |
|---|---|---|---|---|---|
| **Is** | the hardware and operating system | the photo app | one connector | the screen on a port | a spot on a wall |
| **Known by** | its serial | its Node | its Node and number | its maker, model, serial | the name you gave it |
| **Judge** | the Node | the Node, from outside the Player | the Node | the Node | Central |
| **States** | healthy, or Too hot · Storage low · Clock not set | Running · Starting up · Not responding · Stopped (your "offline") | Connected · Disconnected | On · Off · On another input · Not responding | 0036's six words |
| **Its API gains** | serial, kind, name, boot; a health verdict, **new work** that replaces Central's | its state, version and run; today only a restart's steps | its connection, apart from the screen; why nothing is drawn on it | its own state, apart from the port | nothing: what the Player draws stays the evidence |

- **Online / Offline** only says whether a reader can reach the Node: "Offline, last heard 21:04", never why. Each reader judges that for itself, Central in one place. While Central's own side is down, every Node reads **Can't tell**.
- **Running** begins when a new run first answers, never when a Frame shows. "Low on open files" or "drawing without the graphics processor" sits beside it.
- **Not responding**, for a Display, is only one that has answered before. One with no way to say reads **Can't tell**, which is no fault.
- **Why nothing is drawn on a port**, with a Frame or without, picks the card on that screen, as today.

| What happened | Node | Player | HDMI 1 | Display | Frame, when it should be showing |
|---|---|---|---|---|---|
| Rebooted, Player still starting | Online | Starting up | Connected | On | Getting ready * |
| The HDMI cable is out | Online | Running | Disconnected | Can't tell | Not showing: HDMI 1 is disconnected * |
| The Display does not answer | Online | Running | Connected | Not responding | Needs a look: the Display is not responding * |
| The Display is off by its own button | Online | Running | Connected | Off | Not showing: the Display is off * (same for another input) |
| The Player froze | Online | Not responding | Connected | On | Not showing: the Player is not responding |
| Central cannot reach the Node | Offline | Can't tell | Can't tell | Can't tell | Can't tell since 21:04 |

\* A row 0036's tables gain. A silent Display is "Needs a look" because the Player is drawing and nobody knows whether the screen is lit; the design language's example error says "Not showing" and changes. Central takes a dark Frame's cause in one order: a Node it cannot reach, the Player, the port, the Display, and only then the port's own reason ("the photo has not arrived").

> **N2 · general guidance.** Are these the right layers, each showing its own state side by side? I read Q2's "should not each process health independently" as "should **note** each process's health independently", which your examples support.
>
> | | Gives | Costs | You would see |
> |---|---|---|---|
> | **Each layer its own state** (recommended) | the layer at fault is plain | four states to read per Node | the table above |
> | One word per Node, layers beneath | one thing to glance at | that word mixes the layers again | "Node 3f2a9c: Needs a look" |
>
> Your answer shapes the hardware pages and each Node's API. Home keeps one word per Frame either way.

| Ask | Steps | Ends well when the Node states | Ends badly on |
|---|---|---|---|
| **Reboot the Node** | Asked → Accepted → Online again | a new boot | the Node not reached, or not accepting |
| **Restart the Player** | Asked → Stopped → Starting up → Running | the new run is Running | could not stop or start; the new run stops or does not respond; the Node reboots |
| **Install a version** | as Reboot | a new boot on that version | a new boot on another version |

None waits for a port, a Display or a Frame. Central keeps one time limit, in one place: an ask with no end by then reads "Has not come back" and its Frames stop reading "Getting ready". It changes only words: the Node's next statement still ends the ask.

## Canonical shape

- **Domain changes:** the requirements' Player splits into Node and Player; a Binding joins a Frame to a Node's port; port and Display are apart; 0036's tables gain the rows marked *. "Is this the same screen as before" stays Central's record-keeping.
- **Patterns:** [bounded contexts](https://martinfowler.com/bliki/BoundedContext.html), each Node's API an open host service; each layer its own status, as a [Kubernetes node](https://kubernetes.io/docs/reference/node/node-status/) states its conditions apart from its apps.
- **Design rules (choices, not requirements):** 1. Each layer has one judge; readers show its word. 2. No layer's state comes from another's; a Frame only names one as its cause. 3. An ask ends in its own layer, on a statement, not a timer.

## Costs and deferrals

- **Costs:** more than the C you picked: every Node's API changes as well as Central, the console and Home Assistant's side, in one delivery. Sized at the system gate.
- **Gives up:** one "my wall is back" line after a reboot. **Not planned:** Central judging whether a Node, Player, port or Display is well.
- **Gap against Q3, deferred:** what to play, and what the Player did with it, travels on the Player's direct connection to Central, outside the Node's bus. Central stops reading the Player's state from it.
- **Also deferred:** a name you give a Node (Central's record); running on other hardware.

**Next, the system gate:** the Node's API for these layers, a first thin slice, and two alternative shapes with their costs.

---
*History, 2026-12-10: first draft "Pi, photo app, Display, Frame"; revised after your answers on PR 163, then after review.*
