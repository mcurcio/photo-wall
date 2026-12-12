# 0037 — Node, Player, HDMI port, Display and Frame: each layer states itself

**Date:** 2026-12-10 · **Page kind:** decision · **Status:** built, not yet tried whole on a Node: [0038](0038-the-node-api-and-what-each-view-shows.md#as-built-the-last-part); every question is answered, and you asked for the full build. **Next layer:** [0038](0038-the-node-api-and-what-each-view-shows.md). **Builds on:** [0017](0017-node-redesign-r3.md) C3, [0036](0036-home-frame-status-and-wall-actions.md).

**Where am I:** **Domain** › System › Service (skipped: one Central) › Module › Interfaces › Implementation.

**Nothing is asked here.** This design stands on your sentence: **"each layer of the node stack states its own health on its NATS API"**. N3, on [0038](0038-the-node-api-and-what-each-view-shows.md), was answered 2026-12-11: "1. A", the word and a link.

| Your words, 2026-12-10, all guidance | Taken as |
|---|---|
| **Q1:** "'Pi' is not the name for the hardware, because we will support other deployment targets in addition to the raspberry pi. What should the generic unit of hardware be called? 'Device'? 'Host'? What denotes the physical device behind the Displays?" | a generic name |
| **Q2:** "it depends which layer of the stack was requested to reboot. If the Player is rebooted, then the process ends when the player comes back. If the hardware was requested to reboot, then the reboot ends when the hardware comes online. But the UI should not each process health independently -- a hardware device can be online while the Player software is still offline or starting up. And the Player could be online, but the HDMI is disconnected or the Display is unresponsive. All of the parts should be modeled according to their domain. The main failing of the UI today is that these ideas are muddled and mixed." | an ask ends in its own layer; each layer shown on its own |
| **Q3:** "C. And note that were not exclusively talking about 'Centrals records' because each hardware device has its own NATS and is responsible for its own API. So the distributed fleet of player devices should have the proper domain abstractions within their API, and Central is a mere consumer of them." | the layers live in the Node's API |
| **N1**, the hardware's name: "Node" | settled |
| **N2**, each layer its own state: "correct -- each layer has state, reported by the NATS system. the UI should note each layer state _where is matters_. If I am looking at Frames, then I dont need to know if the node or player is online, because I only care about whether the Frame is available." | a view about Frames says whether the Frame is available |
| **N4**, how much to build: "I want the full build." | [the full version](0038-the-node-api-and-what-each-view-shows.md#how-much-to-build) |
| **On the wording:** "A small correction to the wording here: "each layer of the node stack states its own health on its NATS API"." | the base of this design |
| **Chat, earlier:** "The pi itself should be publishing that information over its NATS bus"; "Central/UI should not be falsely equating the Hardware (pi) with the Player (software on the Pi) with the Displays or the Frames."; "the wording should be more precisely attuned to the target layer, while still avoiding internal jargon" | the same cut, in plain words |

## Before and after

| Today | After |
|---|---|
| One box, three names: "Pi 3f2a9c", the photo app id's end, the whole serial | one name, made from its serial by one rule every reader uses |
| "Is it back?" judged four ways, one by a time allowance | the Node states which boot it is on |
| Restart app ends when a Frame shows, so it fails with the HDMI cable out | it ends when the Player is running |
| Central and the browser judge the hardware's health; one program on the box judges the photo app and the dark ports, mixed in one verdict | each layer states its own health, in its own place |
| Views about Frames also say how the Pi and the photo app are doing | they say whether the Frame is available |
| Central hangs HDMI ports and Bindings off the photo app's record | they belong to the Node |

**Changed since your last look:** your last two answers; who speaks for each layer; the Player or the port, not a third program, says why a Frame is dark.

**Requirements:** no answer above was called a rule. [U1 and U6](../requirements.md#failure-visibility-and-recovery) (yours, 2026-09-27) hold: never dark by failure; Central says when it last heard and "does not infer a cause"; [0038](0038-the-node-api-and-what-each-view-shows.md#the-whole-thing-in-one-picture) states one gap against U1, and U6's "detailed, named cause with source and time" is met one press from Home, on the page Find the cause opens. The [Installation model](../requirements.md#installation-model), where "Player" means the box, quotes no owner sentence and is rewritten.

## The hardware's name

| New term | Definition | Why needed; what it replaces |
|---|---|---|
| **Node** | one unit of hardware behind the Displays, with its operating system, HDMI ports and NATS bus | Q1; the requirements' "Player", the console's "Pi" |
| **Node name**, **kind** | "Node" and its serial's last six characters, by one shared rule; what it is built on | one name for all readers; "Pi 3f2a9c" |
| **Player** | only the photo app on a Node | your words; the console's "photo app" |
| **Boot**, **run** | one start of a Node; one start of its Player | what ends a reboot or restart |

A Node now states its serial; today its facts never carry it. The design language stops listing "Node" as jargon.

## The layers

```
 NODE 3f2a9c, on its own bus        ──▶  Central: judges each Frame; keeps Frames,
 ┌──────────────────────────────┐        Bindings, the Show and its log
 │ Node      healthy            │   ──▶  Home Assistant: one device per Node
 │ Player    Starting up        │
 │ HDMI 1    Connected          │   ◀──  What Central wants
 │   Display Samsung 55" · On   │        each port:  Frame, turn, power times, picture, Position
 │ HDMI 2    Disconnected       │        the Player: what to play · the house: room lights
 └──────────────────────────────┘        asks:       Reboot, Restart, Install
```

| | **Node** | **Player** | **HDMI port** | **Display** | **Frame** |
|---|---|---|---|---|---|
| **Is** | the hardware and operating system | the photo app | one connector | the screen on a port | a spot on a wall |
| **Known by** | its serial | its Node | its Node and number | its maker, model, serial | the name you gave it |
| **Who states its health** | the Node's hardware program | the Player, through the program that starts it | the display program | the display program | Central |
| **States** | healthy, or Too hot · Low power · Storage low · Clock not set · Could not start fully | Running · Starting up · Not responding · Stopped (your "offline") | Connected · Disconnected | On · Off · On another input · Not responding | 0036's six words |
| **Its API gains** | serial, kind, boot, how its start went; its health, **new work** that replaces Central's | its state, version and run, today only a restart's steps; why it is not drawing a Frame | its connection, apart from the screen; whether anything is drawn on it | its own state, apart from the port | nothing: what the Player draws stays the evidence |

**Who speaks when a layer cannot:** a Player that is starting, frozen or dead cannot say so, so the program that starts it speaks in its name. A connector and a screen run none of our software, so the display program, which asks them, speaks for each.

- **Online / Offline** only says whether a reader can reach the Node: "Offline, last heard 21:04", never why. Each reader judges that for itself. While Central's own side is down, every Node reads **Can't tell**.
- **Starting up** covers the Player's download too. **Running** begins when a new run first answers, never when a Frame shows. "Low on open files" or "drawing without the graphics processor" sits beside it.
- **Not responding**, for a Display, is only one that has answered before. One with no way to say reads **Can't tell**, which is no fault.
- **Why a screen is dark** is said by whoever knows: the port ("no Frame is placed here") or the Player ("the photo has not arrived"). The card on that screen only picks from what the layers say.

| What happened | Node | Player | HDMI 1 | Display | Frame, while it should be showing |
|---|---|---|---|---|---|
| Rebooted, the Player still downloading or starting | Online | **Starting up** | Connected | On | Getting ready * |
| The Node could not prepare its Player | **Could not start fully**: "needs 3 GB, has 2" | Stopped | Connected | On | Not showing * |
| The HDMI cable is out | Online | Running | **Disconnected** | Can't tell | Not showing * |
| The Display does not answer | Online | Running | Connected | **Not responding** | Needs a look * |
| The Display is off by its own button, or on another input | Online | Running | Connected | **Off**, or **On another input** | Not showing * |
| The Player froze | Online | **Not responding** | Connected | On | Not showing |
| Central cannot reach the Node | **Offline** | Can't tell | Can't tell | Can't tell | Can't tell |

\* A row 0036's tables gain. Bold marks the layer behind the Frame's word. Whether a Frame view also names that layer was [N3](0038-the-node-api-and-what-each-view-shows.md#when-something-is-wrong-with-a-frame): it does not, it links to it.

- **A silent Display is "Needs a look"** because the Player is drawing and nobody knows whether the screen is lit.
- **Which layer is at fault** Central takes in one order: a Node it cannot reach or that could not start, the Player, the port, the Display, and only then the Player's reason for that Frame ("the photo has not arrived"). The card uses the same order.
- **Disconnected while the Display should be off** still counts, and the Frame reads Needs a look, except for a screen the Node has seen drop its signal when switched off.
- **A Display's state is its last answer,** asked only around power changes. Asking each screen now and then was offered and not picked.

## Each view shows the layer that answers its question

From your N2 answer: a view about Frames does not say how a Node or Player is doing; a view about hardware shows the layers side by side. [0038](0038-the-node-api-and-what-each-view-shows.md#what-you-would-see) has every view.

## When an ask ends

| Ask | Steps | Ends well when its layer states | Ends badly on |
|---|---|---|---|
| **Reboot the Node** | Asked → Accepted → Online again | a new boot | the Node not reached, or not accepting |
| **Restart the Player** | Asked → Stopped → Starting up → Running | the new run is Running | could not stop or start; the new run stops or does not respond; the Node reboots |
| **Install a version** | as Reboot | a new boot on that version | a new boot on another version |

None waits for a port, a Display or a Frame. Central keeps one time limit, in one place: an ask with no end by then reads "Has not come back" and its Frames stop reading "Getting ready". The layer's next statement still ends the ask.

## Canonical shape

- **Domain changes:** the requirements' Player splits into Node and Player; a Binding joins a Frame to a Node's port; port and Display are apart; 0036's tables gain the rows marked *.
- **Patterns:** [bounded contexts](https://martinfowler.com/bliki/BoundedContext.html), each Node's API an open host service; each layer its own status, as a [Kubernetes node](https://kubernetes.io/docs/reference/node/node-status/) states its conditions apart from its apps.
- **Design rules (choices, not requirements):** 1. Each layer states its own health (your sentence); readers show its word. 2. No layer's state comes from another's; a Frame's word may only have one as its cause. 3. An ask ends in its own layer, on a statement, not a timer.

## Costs and deferrals

- **Costs:** sized in [0038](0038-the-node-api-and-what-each-view-shows.md#how-much-to-build).
- **Gives up:** one "my wall is back" line after a reboot. **Not planned:** Central judging whether a Node, Player, port or Display is well.
- **Gap against Q3, deferred:** what to play, and what the Player did with it, travels on the Player's direct connection to Central, outside the Node's bus. Central stops reading the Player's state from it.
- **Also deferred:** naming a Node yourself; other hardware.

---
*History, 2026-12-10: first draft "Pi, photo app, Display, Frame"; revised after your answers, then after review, then after N1, N2 and N4.*
