<!-- page-kind: decision -->
# 0038 — The Node's API, and what each view shows

**Date:** 2026-12-10 · **Page kind:** decision · **Status:** [steps 1 and 2](#as-built-steps-1-and-2), [3 and 4](#as-built-steps-3-and-4), [5 and 6](#as-built-steps-5-and-6), [7 and 8](#as-built-steps-7-and-8-what-n3-does-not-hold) and [the last part](#as-built-the-last-part) built; every question answered. The last part has **not been tried on a Node**. **Builds on:** [0037](0037-each-layer-states-itself.md), [0036](0036-home-frame-status-and-wall-actions.md), [0017](0017-node-redesign-r3.md).

**Where am I:** [Domain](0037-each-layer-states-itself.md) (answered) › **System** › Service (skipped: one Central) › Module › Interfaces › Implementation.

**Your words, 2026-12-10, guidance:** "correct -- each layer has state, reported by the NATS system. the UI should note each layer state _where is matters_. If I am looking at Frames, then I dont need to know if the node or player is online, because I only care about whether the Frame is available." And on this page: "I want the full build." "A small correction to the wording here: "each layer of the node stack states its own health on its NATS API"."

**Nothing is asked here any more.** Both answers are general guidance, 2026-12-11:

| You were asked | Your answer, whole | So |
|---|---|---|
| [N3](#when-something-is-wrong-with-a-frame): "should Home and the Frame's page show only its word and a link to the cause, or the cause and its fix as well?" (A was "The word and a link") | "1. A" | a Frame view says the word and **Find the cause**; the fix is one press further away |
| Whether the Identify button moves to the display controller's page or goes ([0029](0029-render-planes.md#what-it-gives-up-costs-and-defers)) | "2. Remove" | the button, its route and its request are gone, and nothing replaces them |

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
| Central and the browser work out how the hardware is doing | each layer states its own health; everyone else repeats it |
| Restart ends when a photo shows, so it fails with the HDMI cable out | it ends when the Player is running |
| A Player started with no screen connected never draws | it draws once a screen is connected |
| A hot Node turns its Frames to Needs a look | they keep reading Showing; the Hardware menu entry says "1 needs you" |

**Requirements** ([U1 and U6](../requirements.md#failure-visibility-and-recovery), yours): the card on a dark screen works with Central away and the Node's own bus stopped; the console names each cause, its source and its time. **One gap against U1** ("the console shows it at once") is left: some screens drop the HDMI signal when switched off, which looks like a pulled cable. For a screen the Node has seen do that, a cable pulled at night shows only on the Node's page ("Disconnected; this screen also does this when off") until the Frame is next due on. For any other, the Frame reads Needs a look at once, and Not showing by day ([built in step 7](#as-built-steps-7-and-8-what-n3-does-not-hold)).

## What you would see

| View | It shows | It stops showing |
|---|---|---|
| **Home** (Wall and Show now: the word alone) | one row per Frame; the house word; one card for a trouble of the whole house (Central, the photo library, a room light), as today | Pi and photo app messages, Restart, Reboot |
| **A Frame's page** | its word, what plays and why; on its setting tabs, whether each setting took | its Pi's health and last contact. "Fed by Node 3f2a9c, HDMI 1" stays, as a link |
| **Hardware** | each Node's state, and any layer at fault on it; **Central's own state**, which has no page today | Frame states |
| **A Node's page** | every layer, each with its state and its fix | Frame states; the names stay, as links |
| **Releases, Update the wall** | each Node's version and progress; the next Node waits until this one's Frames are as available as before | readiness messages |
| **The card on a dark screen** | its cause, as today | — |

### When something is wrong with a Frame

```
  FRAME                            NODE 3f2a9c         ● Online          FRAME
  Kitchen                          Node       ● Healthy                  Kitchen
  ■ Not showing since 21:04  ───▶  Player     ■ Not responding    ───▶   ● Showing
  [Find the cause]                            [Restart Player]
                                   HDMI 1     ● Connected
                                     Display  ● On
```

**Find the cause** (a new term: this link) opens the page of whatever is at fault: a Node's layer, Central, a Scene's Photo source, the photo library, or House › Lights. It stands beside Not showing, Can't tell and Needs a look; when nobody knows the cause, "cause not known". Getting ready keeps its progress.

**N3 · general guidance · answered 2026-12-11: "1. A", the word and a link.** When something is wrong with a Frame, should Home and the Frame's page show only its word and a link to the cause, or the cause and its fix as well? Home showed both, as you accepted on 2026-11-22 ([0036](0036-home-frame-status-and-wall-actions.md)). Your answer sets those two views only.

| | Gives | Costs | You would see |
|---|---|---|---|
| **The word and a link** (recommended) | Frame views stay about Frames; the fix sits beside every Frame it darkens | one more press | "Kitchen: Not showing since 21:04 · Find the cause" |
| The word, with cause and fix folded under it | the fix without leaving the page | hardware words return, one tap down | the same, and "Details" opens "The Player is not responding · Restart Player" |
| Cause and fix in view, as today | the fix in one press | goes against your example, as I read it | "Kitchen: Not showing. The Player is not responding · Restart Player" |

## The Node's API, by layer

**Each layer of the node stack states its own health on its NATS API,** in [the words 0037 lists](0037-each-layer-states-itself.md#the-layers). Each has its own place there, kept, so a reader that comes late reads the current word.

| Layer | Who speaks for it | Its place | It states | It can be asked |
|---|---|---|---|---|
| **Node** | its hardware program | `host/node` | serial, kind, version, which boot; healthy, or what is wrong; how far its start got | Reboot |
| **Player** | the Player tells the program that starts it, which writes it down | `apps/player` | Starting up, Running, Not responding or Stopped; version, which run | Restart |
| | the Player itself | `player/frames` | what it draws on each Frame, or why it cannot | — |
| **HDMI port** | the display program | `display/port-1`, `-2` | Connected or Disconnected; whether anything is drawn on it | — |
| **Display** | the display program, which asks the screen | `display/display-1`, `-2` | On, Off, On another input or Not responding; maker, model, serial | — |

- **In the Player's name:** a Player that is starting, frozen or dead cannot say so, and its own last word would stay "Running". So the program that starts it always holds the pen.
- **In the port's and the Display's name:** neither runs any of our software.
- **Changed by your sentence:** why a screen is dark was to be said by the program that picks the card, for the Player and the port alike. Now each says its own part, and that program says nothing on the API. Cost: about 3–4 hours more.
- **When one of these programs stops,** the Node writes Can't tell over that program's words only. A Node out of reach, or one that fails before its bus starts, can say nothing: readers say Offline, and Can't tell for its layers.

<details><summary>For reviewers: design rules, canonical shape, the Player's states, and the API as a TypeScript sketch</summary>

**Design rules (choices, not requirements)**

1. **Each layer states its own health, complete when read.** One program writes each statement, and none writes for a layer not its own. No reader joins two statements to learn one layer's health.
2. **Every reader uses one reading rule,** in `contracts` and generated into Galleria: Node not reached, or state not written yet: Can't tell; else the word as stated.
3. **An ask ends on [its own layer's state](0037-each-layer-states-itself.md#when-an-ask-ends).**

**Earlier boots, handled once.** The Node's bus is in memory and starts empty at each start, so a reader at the Node never meets an old value. Central drops its copy of a Node's states when that bus starts anew, and counts the Node as reached only after its first read since. This is the one place that compares.

**Canonical shape**

- **Domain:** [0037](0037-each-layer-states-itself.md)'s layers. Central joins them on Hardware as one more thing that states itself. [0036](0036-home-frame-status-and-wall-actions.md) is amended: a Node's own health no longer changes a Frame's word, and hardware causes and fixes leave Frame views.
- **Patterns:** a last word left for readers when the writer dies ([MQTT will message](https://docs.oasis-open.org/mqtt/mqtt/v5.0/mqtt-v5.0.html), here by a [systemd stop step](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html#ExecStopPost=)); a boot identity ([Kubernetes nodes](https://kubernetes.io/docs/reference/node/node-status/)); an ask that names what it ends ([compare-and-swap](https://en.wikipedia.org/wiki/Compare-and-swap)).
- **Rejected: one document per Node,** put together by one program: it speaks for layers not its own, and silences them all when it stops. **Rejected: the Player writing "Running" on the bus itself,** its starter only when it falls silent: two writers of one word, and after a bus restart the older could win.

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
  pictureSize: [number, number] | null;
  picture: "drawn" | "nothing" | "cant_tell";
  whyNothing: PortReason | null;  // null: drawn, or the port knows no reason of its own
}

type PortReason =                 // a cable out is `connection`, never repeated here
  | "off_on_purpose"
  | "no_frame_placed"
  | "no_player";                  // the display program has not heard of a Player

interface PlayerFrame {           // today's FrameReport (contracts/node_state.py), and:
  notDrawn: PlayerReason | null;  // null: drawn, or dark on purpose
}

type PlayerReason =
  | "no_plan"
  | "no_time"
  | "photo_not_arrived"
  | "photo_cannot_be_drawn"
  | "waiting_to_start"
  | "no_photo_for_it";
// One order of fault in contracts, 0037's, read by Central and by the card on the Node.

interface DisplayState {          // one per port
  state: "on" | "off" | "another_input" | "not_responding" | "cant_tell";
  lastAnswered: string | null;    // the Node's clock: shown, never compared
  identity: DisplayIdentity | null;       // contracts/node_output.py, unchanged
  dropsSignalWhenOff: boolean;    // the screen last seen here: its signal dropped when switched off
  lastPowerChange: PowerResult | null;    // contracts/node_output.py, unchanged
}

// Given to Central only. The console goes through Central; Home Assistant only reads states.
// Order of judging: a requestId seen on this boot answers "already_done"; then a boot or run that
// is no longer the current one answers "already_done"; only then is the ask carried out.
// So the same ask delivered twice never starts a stopped Player twice.
interface NodeAsks {              // answered by the Node's hardware program
  reboot(ask: { requestId: string; boot: BootId; reason: string }):
    | "accepted"
    | "already_done"
    | { refused: "already_rebooting" | "reboot_not_possible" };
}

interface PlayerAsks {            // answered by the program that starts the Player
  restart(ask: { requestId: string; boot: BootId; run: RunId | null }):
    | "accepted"
    | "already_done"
    | { refused: "another_in_progress" | "player_not_prepared" };
}
// No answer is Central's outcome, not the Node's: "The Node did not answer". Central does not repeat the ask.
```

An Install stays Central's record of the wanted version, plus a Reboot.

</details>

## How much to build

**N4, answered 2026-12-10 (general guidance): "I want the full build."** So each layer states its own health, and every Node, Central, the console and Home Assistant change together, as one delivery. About 82–115 hours of agent work, 38–54 elapsed in two lanes: estimates, not measurements, 3–4 of them added by the change above.

**Not picked, so not built:** the Node asking each screen now and then whether it is on. A screen switched off by its own button stays Showing until the next power change, as today.

**First slice: pull the HDMI cable, press Restart Player, and it ends "Running"** on the Node's page and in Home Assistant. **Plug the cable back in, and the Frame shows with no second restart.** It also proves the riskiest part, that no reader is told something stale: a reboot never shows the last boot's "Running", and when the program that starts the Player dies, only the Player reads Can't tell.

<details><summary>Build order</summary>

| # | Step, all in one delivery | Your goal it delivers | Hours |
|---|---|---|---|
| 1 | **First slice:** the Player's state and Restart, the Node's boot, the reading rule, read by Central and Home Assistant | a restart ends when the Player comes back | 13–18 |
| 2 | Also in the first slice: the Player draws when a screen appears after it started | never dark by failure | 6–9 |
| 3 | The Node's health, its start and what failed in it; Reboot, Install | a reboot ends when the hardware comes online | 11–14 |
| 4 | Central's records: ports and Frames hang off the Node (beside 3) | Hardware and Player no longer equated | 12–16 |
| 5 | HDMI port and Display apart; the port and the Player each say why a screen is dark | each layer states its own health | 12–18 |
| 6 | Hardware pages, Central's own state, "1 needs you", Home Assistant, the words | each layer's state where it matters | 10–14 |
| 7 | Frame views, Update the wall; what they show of a cause and its fix waited for N3 ([the last part](#as-built-the-last-part)) | Frames say only whether they are available | 10–15 |
| 8 | Delete the old judges; docs, review, the test Node | Central a mere consumer | 8–11 |
| | **Total** | | **82–115** |

</details>

## As built, steps 1 and 2

Branch `feat/node-layers`, 2026-12-10; tried on the test Node 2026-12-11 ([below](#on-the-test-node-2026-12-11)).

**On the Node.** The app broker states the Player (key `player` on the `apps` line, each change also a record on `apps.record.player`); its unit's stop step leaves Can't tell. HostCore states the Node (key `node` on the `host` line: serial, version, boot). The Player draws on a screen that appears after it started. The contracts are `contracts/layers.py` (the closed words and the one reading rule), `contracts/node_player.py` and `contracts/node_state.py`.

**In Central.**

- **Reached.** A Node is reached once the worker has read its whole bus since it connected, not when its link is up. Migration 133 adds `node_links.reached_pipes`. A change of bus drops what the old one had said in the same transaction, so a reboot never shows the last boot's Running. An idle Node writes nothing.
- **Reading.** `central/fleet/node_layers.py` reads both statements: a Node is Online, Offline (the hub is up and does not hold it) or Can't tell (the worker or the hub is down, or has not read it yet); a Player reads its own word only while the Node is Online.
- **Restart Player.** `central/fleet/player_restart.py`, `POST` and `GET /v1/operator/node/devices/{id}/player-restarts`. The request carries the boot and the run stated at the press (409 `node_player_not_heard` when there is none). Its progress is folded on read from the Player's statements, and the first that ends it does: the new run's Running, Stopped or Not responding, a failed stop or start, or another boot. After 180 s it reads "Has not come back" and can still end.
- **Where shown.** The Pi's page has a Player section; Home shares the restart's steps. No Frame word, cause or fix changed (N3 was open).
- **HDMI ports** read Display Host's report once there is one, so a port whose screen appeared late is offered for a Frame with no restart of the Player.

**Departures from the sketch above,** all additive:

1. `PlayerState.boot`: a request names its boot and run from one statement, so no reader joins two.
2. A note `out_of_open_files`: the card tells "ran out" from "running out".
3. The restart's answer is one closed list of four outcomes instead of a `refused` object.
4. Any new run reads Starting up until it first answers, not only the Node's boot and a person's Restart (Display's own Weston restart also starts one). A run the broker finds when it starts again reads Can't tell until it answers or misses, unless the broker before it had found that run gone or not responding: that is kept for the boot, so a dead or frozen Player's card and its time outlive a restart of the broker (issue #137).
5. `NodeState` had no `kind`, `start` or `wrong` yet: [step 3](#as-built-steps-3-and-4).

### On the test Node, 2026-12-11

At commit `063738d1`:

| Tried | Result |
|---|---|
| Restart Player with the HDMI connector forced off | ended at Running in 6 s |
| A screen turned on after the Player started | drew with no restart |
| The last boot's Running shown after a new boot | never reappeared; shown by restarting the services with a substituted boot id, not by a true reboot |
| The app broker stopped | only the Player read Can't tell |
| A dead and a frozen Player's card across restarts of the broker and the health judge | kept its first time; for the dead one also with the bus stopped |
| **A start with no screen connected** | **failed:** Weston exits when it has no screen, its unit reached its start limit and stayed failed with the display controller, and a screen that appeared later stayed dark |

The no-screen start is fixed after that commit: Weston's packaged configuration lets it start and stay up with none ([units](../display-host-backend.md#units-and-weston-incarnations)). With the same setting added by hand on the test Node, Weston stayed up, the Player read Running with no note, and the picture was up 0.8 s after the connector came on. The bench of the packaged fix is still to come (NOT RUN), and so is a true reboot.

Until Install gives a Node this release, its Player reads Can't tell and cannot be restarted from the console.

## As built, steps 3 and 4

Branch `feat/node-layers`, 2026-12-10; tried on the test Node the same day, and [what that found](#found-on-the-test-node-steps-3-and-4) is fixed after it.

**Step 3, on the Node.**

- **Its health.** HostCore states what is wrong with the Node beside its serial, kind, version and boot: too hot, low power, storage low, clock not set, start failed, a part of its software stopped; none is Healthy. One judge, `appliance/host/node_health.py`; its unit's stop step leaves Can't tell. Each change is also a record on `host.record.node`.
- **Its start.** The step it is at (handoff, storage, prepare the Player, done) and, when one failed, why, with the bytes needed and the room there was. The Player's program starts once the start is done, and says Stopped, not prepared, when it failed.
- **Reboot.** The ask names the boot it ends and is carried out at most once on it. `HostBase` and the old Reboot are gone.

**Step 3, in Central.**

- **A Reboot and an Install end on the Node's next boot,** by its own statement alone (`central/fleet/pi_reboot.py`): asked, accepted, online again. No Frame and no Player is part of it. Migration 135 ties an Install to the reboot that carries it.
- **The Node's page** has a Node section, and its newest reboot with its steps. The list of earlier reboots is gone from the page; they stay a week in Central's event log.
- **Home and the Frame's page** kept every word, cause and fix they had (N3 was open).

**Step 4, in Central.**

- **Records.** Ports, Frames, picture history and Position trials hang off the Node (migration 134). A port is recorded with no Player enrolled. `central/infra/node_players.py` is the one join to a Player.
- **The API.** A Frame is bound to a Node's port (`PUT /v1/operator/frames/{id}/binding` with `device_id`, `output_id`, `expected_generation`); Retire and Identify are `POST /v1/operator/node/devices/{device_id}/retire` and `…/outputs/{output_id}/identify`. Refusals name the Node: `unknown_node`, `unknown_or_retired_node`, `node_bound`. Identify on a Node with no Player answers `identify_unsupported`. The old addresses are gone.
- **The console** joins a Frame and a port on the Node and the port, in one place (`join.js`). What is the Player's own (last heard, its enrolment) is found through `playerOfNode`.
- **A light sensor wired to a Node** is addressed by the Node, not its Player (migration 136).

**Departures from the sketch above:**

1. `kind` and `start` may be null: the hardware or the stage records do not say.
2. The reboot's answer is one closed list of four outcomes, as the Player's restart is.
3. `PlayerState.why_stopped` (ended, could not start, not prepared), so "its software could not be prepared" is the Player's own sentence and no reader joins two statements.
4. `failed.reason` is the stage record's fault token; the two sizes are as sketched.

**Choices (design choices, not requirements):**

1. Storage low is under 64 MiB free on `/run`, clear over 128 MiB. To check against the test Node: a healthy one must not say it.
2. Low power clears after 60 s without it; the clock has 120 s after power-on; too hot is the existing 80 °C band, and clears under 75 °C.
3. The app broker no longer requires the prepare step, so it can say Starting up and Stopped. The card on a dark screen keeps its codes.
4. A start that fails at handoff has no one to speak for the Player: Can't tell.
5. One limit for a reboot and an Install, 600 s: past it a reboot reads late, and the Node's later word still ends it. An Install is over then, and keeps its version: a release from before a Node stated its boot never says it started.
6. An Install whose reboot was not delivered ends at once and keeps the version. While another reboot is queued, the Install waits.
7. Reboot is refused at the press while Central does not hear the Node.
8. A demo Player's Node has no serial and is left out of Hardware.
9. The inventory lists only ports an enrolment named, though Central records the others.
10. A retired Node and its Player are retired in one transaction; a Node with no Player can be retired by the API.
11. File and job names keep `pi_reboot` and `RebootPi`: step 6 changes words, not these.

### Found on the test Node, steps 3 and 4

Fixed after the try, each held by a test, and tried again on the test Node at `5fca4f08` (2026-12-11):

| Found | Now |
|---|---|
| "needs 0.2 GB, has 0.2 GB" for a Player image that did not fit | sizes in MB when GB would hide the difference: "needs 221 MB, has 159 MB" |
| After the deploy, a reboot the old Central had delivered read "The Node did not answer" | a reboot asked before an ask named its boot is left out: how it ended was not recorded |
| An Install of an older release read "restarting" for ever | it ends at the limit ([choice 5](#as-built-steps-3-and-4)) |
| A display not set to Automatic makes Display restart Weston once after a start; the Player read Stopped for 5.5 s | it reads Starting up until its new run answers. **Its second run on such a display is expected;** if Weston never comes back, the Player reads Stopped |
| A start that failed at handoff blamed an older release for the silent Player, and showed a raw token | "The Node could not start fully, so it cannot tell what its Player is doing", and plain words for each handoff fault |
| A Node back on another version read "Online again: Did not happen" | Online again has its time, and the sentence says "Started on another version" |

**Identify** on a free port was refused in this try: the Player had not offered it since [0029](0029-render-planes.md). You have since had it [removed](#as-built-the-last-part).

**A Node still on the released version** states none of this: what its page and each ask then say, and the order to deploy, are in the [runbook](../runbook.md#a-node-on-an-older-release-and-the-deploy-order). That order worked twice on the test Node on 2026-12-11 (builds `f230db6d` and `5fca4f08`) against a Central run on the owner's network. Two limits of that try: the Node did not netboot this branch's own base image, and no production data was used.

## As built, steps 5 and 6

Branch `feat/node-layers`, 2026-12-11. **Not tried on a Node yet (NOT RUN).**

**On the Node (step 5).**

| Key on the Node's bus | Who writes it | What it says |
|---|---|---|
| `port-<output>` on the `display` line, each change also a record | the display controller; once it has stopped, its unit's stop step (Can't tell) | the HDMI port: connected or not, the picture size, whether a picture is drawn and, when not, why |
| `display-<output>` on the same line, each change also a record | the same two | the Display: its own last answer, when it was last asked, its name |
| `frames` on the Player's line, now with `not_drawn` | the Player | why a Frame something is wanted on is not drawn. The line's major is 2 |
| `player` on the `apps` line, now with `wrong_since` | the app broker and its stop step | since when the Player has been stopped, not responding or out of open files |
| the `health` line | **gone** | it carried one verdict over all the layers |

The two records were first written with [0055](0055-a-page-on-each-pi.md) (`display.record.port`, `display.record.display`); until then the display controller put the state alone.

- **The card on a dark screen** is chosen from the same statements, taken on the Node itself, so it works with Central away and the bus stopped. One rule, `contracts/fault_order.py`, chooses for the card, for a port's line on the Node's page and for a dark Frame's cause: the Node, its Player, the port, the Display, then the Player's reason for the Frame.
- **Home and the Frame's page** kept every word, cause and fix they had (N3 was open); a test holds each code to what it read before.

**In Central and the console (step 6).**

- **Who needs a person** is one answer, `needs_you`, worked out in `central/fleet/needs_you.py` and served with the fleet host read. A chip's colour, the list's order and the menu's count all come from it.
- **Central states itself** (`central/fleet/central_layer.py`): above the Nodes on Hardware, and on the Central mark in the top bar.
- **Hardware** lists Nodes worst first, with a chip per thing to know. **A Node's page** has one section per layer, each with its own word, its one fix and its Details: Node, Player, each HDMI port with its Display inside, Light Sensor, Danger zone. The Health, Software and Connection sections are gone; their values stand under Details with no verdict.
- **The menu** says "1 needs you" beside Hardware, and the number is on More on a phone.
- **Home Assistant** has one device per Node: the Node, its Player, its HDMI ports and their Displays ([runbook](../runbook.md#room-lights-and-home-assistant)).

**Departures from the sketch above:**

1. A seventh reason for a Frame not drawn, `player_cannot_draw`: the card has had it since 0031.
2. A Display states one word (`on`, `off`, `another_input`, `not_responding`, `cant_tell`), always with when it last answered.
3. The times a fault counts from are stated only once they have lasted the allowed 120 s, by the layer that states them. No reader keeps a window.
4. `output-<output>` stays beside the two new keys: it answers Central's document, the others are the layers. "A display is connected" stands in two keys of one writer.
5. The calibration code names the Node by its serial (`PWCT3`), not by its device id: a longer text makes the code's squares smaller in a photo.

**Choices (design choices, not requirements):**

1. The port's times are kept over a restart of the display controller, so a Weston crash does not hide a card for two minutes.
2. The Player's reason for a Frame counts only while the Player is Running.
3. While the display controller is stopped, its ports read Can't tell and no Frame has a cause from them; a Player that has stopped or does not answer is still its Frames' cause, since that is the Player's own word. A restart of Weston shows this for a few seconds.
4. A Display is Not responding only if it has answered before; one that never answers is Can't tell.
5. "This display drops its signal when it is off" is learned per display and forgotten at a reboot.
6. Every HDMI connector the kernel lists is stated, so one never plugged into reads Disconnected.
7. The count is of Nodes and Central, not of faults: a Node that is hot and whose cable is out is 1.
8. Central counts in it. A job that keeps failing is an alarm only for showing, planning and settling.
9. A reboot, an Install or a restart under way keeps the Node's Offline and the Player's Stopped out of the count.
10. While a Player is Starting up, the card does not say that nothing is to be shown: the start is the reason, and the card waits for what the new run says.
11. A port the Player draws a black ground on, because the Frame has no photo, says why on the Node's page. The port's own word stays "drawn".
12. A reboot that is late on a Node whose release never names its start reads Can't tell, not "Has not come back": nobody can tell whether it restarted (choice 5 of steps 3 and 4 stands).
13. What a *request* to a Node or its Player answered (a reboot, a restart) is worded once, with no "Pi" and no "photo app" in it, and says why once. (Home asks neither any more: [the last part](#as-built-the-last-part).)
14. Home Assistant keeps each device's identifier and each entity's id, so no automation breaks; the device's name and model change.

**No migration.** The old health line's rows go when Central next reaches the Node.

**What it costs.** The fleet host read, asked every 15 s, takes about three times as long as before: with 20 Nodes and 40 Frames 5.1 ms at best, 6.7 ms in the middle (it was 1.8 and 2.1 ms). That misses the cut's own limit of twice. The display line's store grows from 178,589 to 187,317 bytes, with no new memory line.

**Under a new Central, a Node on an older release** loses the cause of a dark Frame (since step 7 its Frames read Can't tell). **A new Node under today's Central** reads Can't tell on Home while its photos keep playing. Both end when both sides run this release ([runbook](../runbook.md#a-node-on-an-older-release-and-the-deploy-order)).

What waited here for steps 7 and 8 is built, or is listed under [steps 7 and 8](#as-built-steps-7-and-8-what-n3-does-not-hold).

## As built, steps 7 and 8 (what N3 does not hold)

Built 2026-12-11 in [#165](https://github.com/mcurcio/photo-wall/pull/165). **NOT RUN on a Node.** N3 was open, so this part removed, folded and linked nothing in a Frame view. What it says of Home's cards and buttons is replaced by [the last part](#as-built-the-last-part).

**What changed**

- **A Frame's word comes from what its Node, Player and port state.** Central reads no session and no health verdict for it any more. The changed rows are in [0036's amendment](0036-home-frame-status-and-wall-actions.md#amended-2026-12-11-a-frames-word-from-the-layers).
- **A hot Node leaves its Frames alone.** They keep reading Showing; Hardware and Home's "Pi fault" card say it.
- **A cable that is out counts.** The gap against U1 is closed, with the one exception named there.
- **"The photo could not be drawn" is a real failure now:** the photo could not be decoded or had no room, or it was ready and allowed to start for more than 5 s and still was not drawn (`player/frame_black.py` `DRAWN_WITHIN_SECONDS`). One still being made ready "has not arrived".
- **Update the wall** waits for what each Node states ([runbook](../runbook.md#releases-and-update-the-wall)).
- **The console judges no heat and no silence.** Home's card and the Frame page's line repeat the Node's word at Central's severity.
- **Home Assistant's Showing** uses the same rule as Central (`contracts/layers.py` `frame_showing`).
- **A Node is retired in one place,** `devices.retired_at` (migration 137). `players.retired_at` is gone, and a Node whose Player alone was marked retired is retired. `output_losses`, `player_show_state`, `player_contacts` and `plan_offers` stay the Player's.
- **The fleet host read is smaller:** no `thresholds`, no `bus_link`, no `boot`.

**Departures:**

1. 0036 read photos being prepared as Getting ready. That ends where the Player states that the photo has not arrived: the Frame reads Not showing, "The photo has not arrived on the Pi yet." U1 asks that the console and the card name the same cause. A design choice, not a ruling.
2. "Can't reach its Pi" asks for the Node's link alone, not the Player's session. Silence decides no Frame's word.
3. Three Display rows of [0037](0037-each-layer-states-itself.md) are not built: while it should be on, a Display that does not answer, is off by its own button, or shows another input. Their last answer comes only from around a power change, so it can be hours old. They wait for a timed check of each Display.

**Choices (design choices, not requirements):**

1. A cable that is out by day is Not showing; while the Display is meant to be off it is Needs a look.
2. A screen seen to drop its signal when off reads Can't tell, not Disconnected, while it is meant to be off. One function (`cable_word`) says it for Hardware's count and for the Frame.
3. A Player that is starting up makes its Frames Getting ready, also under Night off.
4. A stopped Player is the Frame's cause even when its software could never be prepared; why is on the Node's page.
5. A screen that has not heard from the Player is the Player's fault, no longer Central's.
6. "Nothing to show" with no reason stated is Not showing, "for a reason this Central does not know".
7. Update the wall waits for the Frames that were available when it sent the reboot, and pauses at once on a Player that has stopped or does not respond.
8. Home's "Pi fault" card takes the Node's word and Central's severity.

**What it costs:**

- **A Node on an older release under this Central:** its Frames read Can't tell ("… has sent no report about this Frame") while their photos keep playing. Home adds "No Pi report: It has not reported its own health yet.", and Home Assistant's Showing is unknown.
- **Home Assistant does not know when a Display is meant to be off,** so at night a screen that drops its signal reads not showing there.
- No bus key and no wire version changed. The deploy order stands: every Node, then Central, then Galleria.

What waited here for N3 and for your word on Identify is built: next section. What still waits is [listed there](#what-still-waits).

## As built, the last part

Built 2026-12-11 in [#165](https://github.com/mcurcio/photo-wall/pull/165). **NOT RUN on a Node,** and no production data was read.

**What you see**

- **Home** lists each Frame that needs a look on one line: its name, its word, since when, and **Find the cause**. Two Frames of one Node are two rows with the same link. A trouble of the whole house (Central, a photo library, a room light) is one card with one link, and the Frames it explains have no row.
- **A Frame's page** says the same in its header. "Fed by Node 3f2a9c, HDMI 1" is a link.
- **The fix is two presses away:** Find the cause, then the button. The link opens the Node's page at the part at fault, Hardware (Central), the Scene's Photos step, Settings › Photo library or House › Lights, and that place says what to do.
- **"cause not known"** stands in the link's place when nothing states a cause.
- **Restart Player and Reboot the Node** are on the Node's page alone. So is everything the Node says of its own health.
- **Identify is gone** from the console, Central, the wire and the Player.

**How**

- **Central names the place, never the cause.** A Frame's status carries `cause_at` (a Node and its part, Central, a Scene, the library, the lights, or nothing) and no problem, fix or action. The console turns the place into an address in one function (`domain/find-the-cause.tsx` `causeHref`).
- **One rule chooses it:** the first layer, in the one order of fault, that states something wrong or cannot tell.
- **Since** is when the Frame's *word* began. Another cause under the same word does not move it.
- **Central records the change when the Node's statement arrives.** The commit that stored it wakes the scheduler (`central/infra/node_statement_wakes.py`), so Home's time no longer creeps forward between two ticks.
- **Can't tell comes at once** when Central cannot reach the Node, and a Node notices a dead link within 15 s: its bus asks every 5 s and closes at the third silence ([0017](0017-node-redesign-r3.md), C19).
- **Migrations:** 138 drops the Identify request; 139 clears the six retired causes from kept rows.
- **Gone:** six causes nothing raised, `can`, the console's words for causes and fixes, Home's cards from the Player's and the Node's other reads, and the routes `…/frames/{id}/status`, `…/frames/{id}/central-error` and `…/outputs/{id}/identify`.

**Choices (design choices, not requirements):**

1. The time is Central's, at the moment it recorded the statement. Taking the layer's own time was rejected: it is the Node's clock.
2. A dark port's own time, on the Node's page, is the Node's ("by the Node's clock"). The two can differ by seconds, and the page says why.
3. Showing means one thing everywhere: the picture is on the screen now. A screen off on purpose is not Showing in Home Assistant either; Home reads Resting.
4. 15 s is above the 10 s write stall the bus already allows, so a slow link is not cut.
5. The release a Node runs is read from the Node's own statement everywhere.
6. The Player's connection keeps its list of abilities, now empty: it is where a later ability is named, not Identify's.
7. The console lists library cards of its own only for a library no house card and no Frame's row already leads to.

**What it costs**

- **One more press to a fix,** which you picked, and no hint on Home of what the fix will be.
- **Without Identify,** two new Nodes on one shelf are told apart by plugging in one at a time, or by the Display's make, model and serial ([runbook](../runbook.md#bind-an-hdmi-port-to-a-frame)).
- **A Node on an older release** reads Can't tell for its Frames; Find the cause opens its page, which says so and links to Releases.
- **A Scene the console cannot edit** (child Scenes, see-through photos, settings per Frame) has no Photos step. Since the fix round its notice says what the last planning pass could not do with it, as the Photos step would.
- **On a phone** (390 × 844) three troubled rows end at 577 px, and the first wall starts at 705 px.

### The fix round, 2026-12-11

The one review over the whole delivery, with the test Node's findings. **What changed:**

- **A new Player under the old Central takes its plan again.** A Frame report leaves out why a Frame is dark while there is no reason, so the Central before this one reads it. Galleria's decoder now asks only for a schema's required fields. A report that does carry a reason is still refused whole by the old Central: keep the time between the two deploys short.
- **A Scene's trouble is the Scene's.** A Scene with no photo that fits, or an empty or unreadable Photo source, no longer makes Central read At fault (`central/planning_codes.py`, read by Home and Hardware alike). Central's Details name each issue that is its own with the Planner's reason, and the Scene's Photos step says a refusal.
- **A Player whose software could not be prepared** is the Node's to state: Find the cause opens the Node's section, and the Player's line links there.
- **A Frame report counts only once the show link has read the Node since it started**, so an earlier start's report never reads Showing.
- **Home Assistant's Showing** follows the Node's statements also with no report for the Frame, and is unavailable only while the Node cannot be read.
- **A bind and an enrolment take the Node's row first**, as the report judge does, so they no longer deadlock with it. A stalled job of an older shape is closed by the rescue.

**Still open** ([errata](../../.claude/errata.md), E-NL-FIX-1 to 9): an older Central still drops a whole statement that carries a field it does not know; an older release's version is not named; "the photo has not arrived" lands where nothing names the photo; `since` can move within the first second before the status step keeps it.

### The three items #165 left open, 2026-12-11

Built in [roadmap 3b-i](../roadmap.md#3b-i-home-and-phone)'s pull request. **NOT RUN on a Node:** the bench step is to pull the test Node's cable and time Online to Offline on its page, and to change a Display's signal range and time the blank screen.

- **"Last heard" is when Central last read the Node.** It is Central's time of its last read that the Node's bus answered. The Node's link keeps it while it reads, and tells it once, when it loses the Node (`nodeapi/hub.py` `NodeLink`, `LinkStore.unreached`; kept in `node_links.last_heard_at`, migration 140, which also drops the unread `linked_changed_at`). Before, it was the Node's newest change, which on a quiet Node can be hours older. The Node's page and its Frame's power page show the same value, by one rule: only while the Node reads Offline.
- **Offline within 15 s, held back by the hub.** Central's own link loses a silent Node within about 6 s, and the Node reads Can't tell. Offline needs the hub to drop the Node's leaf. The hub used nats-server's default ping (every 2 minutes), so it kept a silent leaf until the WebSocket relay under it closed. That relay is Central's leaf bridge, under uvicorn's WebSocket keepalive: a ping every 20 s and a close 20 s after one goes unanswered, so up to 40 s. That fits the bench's 33 s, 23 of them Can't tell. Now the hub pings its WebSocket connections every 3 s (`node_bus_accounts.py` `HUB_PING_INTERVAL`) and closes one after three pings in a row go unanswered. The relay closes with it. A Node whose bus is stopped (SIGSTOP, as a powered-off Pi: no FIN) read Offline after 8.0 s, three runs out of three (`tests/integration/test_central_node_offline_time.py`, which also times its return to Online). The worst case is about 4 × 3 s plus one look of Central's (2 s), so 14 s. No timer was added to Central: the hub's ping is the event.
- **The display controller stops at once.** The stop path before #165 was the same: one worker after another, each joined for up to 5 s. That covered power, picture (two workers per port), screen turns, regions, and Central's card with its bus reader, then CEC `--clear` at up to 2 s per device. So a worker in a DDC/CI, CEC or shell call held the stop. #165 changed only what comes after the stop: the unit's `ExecStopPost=` last word, at most 3 s, which a crash runs too. Now every worker is told to stop and none is waited for, and `cec-ctl --clear` runs once at up to 0.25 s per device (`runner.py` `_stopping`). In the test, with every worker in a 10 s call, the process left within a second of SIGTERM. With the old joins it took 9.8 s, close to the bench's 10.7 s. Which worker the bench caught was not measured.

**Choices (design choices, not requirements):** the hub's ping is 3 s, not the Node's 5 s, because 4 × 5 s would miss 15 s. A slow link is cut after about 9 to 12 s of silence and dials again. The last heard time is Central's worker clock, not the database's, since the link is what reads.

**What it costs:** a Node that went before this release's first read of it, or before any link of a newly started worker read it, has no last heard. A controller cut off mid-call leaves that DDC/CI or CEC call to the display. Its files are written whole, so nothing is half written. The last word still adds up to 3 s, plus starting Python, to Weston's restart.

### What still waits

- **A Display that does not answer, was switched off by its own button, or shows another input, all while it should be on:** its Frame reads Showing until a timed check of each Display exists. You were offered that check and did not pick it.
- **The release a Node runs is still stated twice on the wire** (`HostFactsState.base_tag`, `NodeState.version`). Nothing in this Central reads the first; the Central before it ends an Install by it, and Nodes are updated first, so it leaves in the next delivery.
- **A Node's name on the screen of a free port.** Nobody asked for it, and it changes the Node's software.

## Costs and deferrals

- **The day it ships,** an old Node refuses the new Reboot. The order: new version on every Node from today's Central, then update Central, then Galleria. It worked twice on the test Node ([limits](#found-on-the-test-node-steps-3-and-4)); if it fails, each Node must be given the new version, then switched off and on by hand.
- **A part of the Node that hangs without stopping** keeps its last word until it is restarted.
- **"1 needs you"** (on a phone, on More and inside it) is new in the design language.
- **Deferred:** what to play still reaches the Player on its own connection to Central; naming a Node yourself; other hardware.

**Next:** a try on the test Node. Nothing here waits for an answer from you.

---
*History, 2026-12-10: first version, from the system design and the console design; revised after two reviews; N4 answered, each layer speaks for itself.*
