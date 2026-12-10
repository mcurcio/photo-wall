# 0037 — The Pi, its photo app, the Display and the Frame: four domains, each its own judge and words

**Date:** 2026-12-10 · **Page kind:** decision · **Layer:** domain · **Status:** proposed, not built; 3 questions open. **Builds on:** [0017](0017-node-redesign-r3.md) (a Pi's bus identity is its serial), [0034](0034-central-schema-consolidation.md) (the host line), [0036](0036-home-frame-status-and-wall-actions.md) (Central composes a Frame's status; the console words codes).

**Where am I:** **Domain** › System › Service › Module › Interfaces › Implementation. Service is skipped: one Central and its worker.

**You are asked, as the domain's owner:** is the four-way cut right, is the naming a rule (Q1), where a reboot's progress ends (Q2), and which of Central's records this delivery re-cuts (Q3).

| # | Your words (2026-12-10, chat) | Kind |
|---|---|---|
| G1 | "Is this a problem with the UI that Central publishes, or with Centrals data model? Does Central get the serial number from the pi? The pi itself should be publishing that information over its NATS bus" | guidance |
| G2 | "This sounds like a domain leak. Central/UI should not be falsely equating the Hardware (pi) with the Player (software on the Pi) with the Displays or the Frames." | guidance; Q1 asks whether its naming is a rule |
| G3 | "the wording should be more precisely attuned to the target layer, while still avoiding internal jargon" | guidance |

| Open question | Wants | Section |
|---|---|---|
| Q1 Is "Pi = the hardware, Player = the photo app on it, neither a Display nor a Frame" a rule? | absolute requirement | [The four domains](#the-four-domains) |
| Q2 Does a reboot's progress end at "Pi started again", or carry on to "photo app showing"? | general guidance | [Design rules](#design-rules-design-choices-not-requirements) |
| Q3 Which of Central's records does this delivery re-cut? | general guidance | [What happens next](#what-happens-next) |

## Before and after

**G1, answered: Central's data model and what it publishes, not the UI alone.** Central already gets the serial from the Pi itself, twice: in the Pi's request at every network boot, and as the Pi's identity on its bus (each Pi connects to the bus as its own serial, [0017](0017-node-redesign-r3.md)). Central serves no name made from it, and it hangs a Pi's HDMI ports and its Frames' bindings off the photo app's enrollment record, so the console reaches for the Player to name a Pi.

| What you see now | The leak | After |
|---|---|---|
| "Pi device-9f3c…" (64 hex) until a second read lands; always on House › Lights | Central serves no Pi name; the browser works one out | "Pi 3f2a9c" in every read, served by Central |
| One Pi, three names: "Pi 3f2a9c" (Pi page), the photo app id's last six (Frame page), the whole serial (Home Assistant) | three naming rules | one name |
| "Is the Pi back?" judged four ways: the browser's reboot (a bus start noted at the press, or the Frames' statuses); Frame status (a bus restart counts as a boot); an install's restart (a time allowance); the Update wall's "Rejoined" (the photo app's enrollment and the Frames) | a Pi event read from other domains' signals, and from a timer | one Pi fact: the Pi states that a new boot began |
| Pi health judged three times: on the Pi (only for an HDMI port with a screen connected), in Central's Frame status (too hot, clock in doubt), in the browser ("Host Management last reported 0 s ago") | the Pi's health tied to a Display; three judges | one judge, on the Pi, needing no screen |
| "No Panel listed at the Player app's last enrollment" on an HDMI port | a Display read from the photo app | the Display as the Pi's display line reports it |
| Hardware list: column "Player"; standing "Feeds 2 Frames"; health only for a Pi that feeds a Frame | a Pi's standing taken from Frame bindings | the Pi's own standing and health; its Frames as a link |
| In Central's records, HDMI ports and bindings hang off the photo app's enrollment; a Pi has two "retired" stamps | the data model equates Pi and photo app | ports and bindings belong to the Pi; one retire stamp (Q3) |

**Checked and unchanged.** Display against Frame: a Frame reads its Display's size and names it as a cause (downstream, allowed); the screen's turn stays in the Frame's Position, as [0030's R3](0030-frame-box.md#requirements-bind) agreed; the Display's settings sit on the Frame page in their own section. Restart app ends on the photo app's own statement of what it draws, so it stays as built.

## Requirements

None yet. The global rules (one concept one domain, each domain its own judge, never derive one concept's state from another's signals, Players self-sufficient, events not timers) are background. [requirements › Installation model](../requirements.md#installation-model) defines **Player** as "Replaceable embedded computing appliance serving one or more Frames", with no owner quote: an assumption G2 contradicts, settled by Q1.

| New term | Definition | Why needed | Existing term it could be |
|---|---|---|---|
| **Pi** | The box: board, power, heat, storage, network, its HDMI ports, its boots, its software below the photo app | G2: "the Hardware (pi)" | "Player" in the requirements (Q1); the Node on the bus (kept) |
| **Photo app** = **Player** | The software on a Pi that draws its Frames | G2: "the Player (software on the Pi)" | the console's "photo app" (kept) |
| **Pi name** | "Pi" and the serial's last six characters, served by Central | G1, G3: one name | the console's Pi handle (kept as the one rule) |
| **A boot** | One run of a Pi, from start to the next start, named by the Pi | "the Pi started again" | the Pi already names it at network boot and on its bus records; the bus's own start is not one (a bus restart changes it) |

## The four domains

The Pi and its photo app are judged on the Pi, so each holds its own word while Central is away; the Display and the Frame are records Central keeps. Frame status is downstream of all three.

```
  ON THE PI: equipment, judged where its facts live          IN CENTRAL: kept records
  ┌────────────────────────────────────────┐
  │ Pi 3f2a9c          verdict: Running,   │── its verdict ─────────────────┐
  │                    Too hot, new boot   │                                │
  │  HDMI 1, HDMI 2 ───── what each sees ──┼──▶ Display "Samsung 55"" ──────┤
  │                                        │    (its record and picture     │
  │ Photo app (Player) verdict: Running,   │     follow the screen)         ▼
  │                    Stopped             │── its verdict ──────▶  Frame "Living room left"
  │  states what it draws on each Frame ───┼── evidence ─────────▶   status names a cause,
  └────────────────────────────────────────┘                        never feeds one back
           ▲
           └── Binding: a Frame names the Pi and HDMI port that feed it
```

| | **Pi** | **Photo app (Player)** | **Display** | **Frame** |
|---|---|---|---|---|
| **Is** | the box | the software drawing the Pi's Frames | the screen on one HDMI port | a spot on a wall |
| **Identity** | its serial | the photo app on that Pi | maker, model, serial the screen reports over HDMI | the Frame you named |
| **Its facts** | what the Pi states: host facts, metrics, boots | what the photo app states: its run, what it draws on each Frame | what the Pi's display line reports; its picture as set | Central's record; what the photo app draws, as evidence |
| **Judged by** | the Pi | the Pi | Central (same screen, ready, picture) | Central ([0036](0036-home-frame-status-and-wall-actions.md)) |
| **Its words** | Pi 3f2a9c · Running · Starting · Too hot · Retired; Central's own "Can't reach since 21:04" | photo app · Running · Stopped since 21:04 · Restarting | Samsung 55" · on HDMI 1 · On · Off · Not answering · Not connected | Showing, Resting, Getting ready, Not showing, Can't tell, Needs a look |
| **Never says** | Player, Host Management, a report's age as its state, "feeds" as its standing | Player app, enrolled, a part's internal name | Panel; anything the photo app said about it | a Pi's or app's state as its own: it names the failing part |

| Joins the four | Owner | States | Not its job |
|---|---|---|---|
| **HDMI port** (requirements: Output) | the Pi: the port and what it sees; Central keeps its wanted state (power times, turn, which Frame) | free, or feeding a Frame; a screen seen, or none | naming the Display, judging a Frame |
| **Binding** | the Frame: a person's choice of the Pi and port that feed it | bound, unbound | naming the photo app's enrollment |

Retirement is the Pi's: one stamp, written where a Pi is retired; the photo app's enrollment never carries a second.

> **Q1 · absolute requirement.** Is this a rule: *"'Pi' names the hardware and 'Player' (the photo app, in the console) the software on it; neither is a Display or a Frame, in the requirements, Central's records and served names, and the console"*?
>
> | | Gives | Costs | You would see |
> |---|---|---|---|
> | **Yes, a rule** (recommended) | later designs are held to it; the requirements' Installation model is rewritten (Player → Pi for the box) | Central's records must follow (Q3's option C, now or later) | the four columns above, everywhere |
> | Guidance only | this delivery follows it; a later design may weigh it against cost | the requirements keep "Player = appliance", and the next design may repeat the leak | the same pages now |
>
> Your answer decides whether the requirements glossary changes in this delivery. "One concept, one domain" (yours, 2026-10-24) already holds; only the naming is asked.

<details><summary>Background</summary>

Today "Player" means the box in [requirements](../requirements.md#installation-model) and in the console's [object model](../operator-console-design.md#2-the-object-model) ("Pi" → "Player"), while Central's Player record is the photo app's enrollment (its key, token and session) and the box is a separate device record. Home Assistant lists each Pi as a device of model "Player".
</details>

## Canonical shape

**Domain changes:** the requirements' **Player** splits into **Pi** (the box) and **Player** (the photo app); the console object model's Pi row maps to the requirements term **Pi**; HDMI ports and Bindings belong to the Pi, not the photo app. Frame and Display are unchanged.

| Pattern | Where |
|---|---|
| Bounded contexts and a context map, upstream and downstream ([Fowler](https://martinfowler.com/bliki/BoundedContext.html), Evans' DDD) | the four domains; Frame status downstream of the other three |
| Self-describing equipment (Home Assistant's [device registry](https://developers.home-assistant.io/docs/device_registry_index/): name, serial) | the Pi known by its own serial; Home Assistant shows the Pi name |
| Published language at the edge | Central serves codes and names; the console words each domain in its own place |

## Design rules (design choices, not requirements)

1. **Each domain is judged where its facts live.** The Pi and its photo app on the Pi; the Display's record and the Frame in Central. Central relays and composes; the console words codes and never works out a name, a state or "is it back".
2. **A domain's state comes only from its own statements.** Frame status may cite the others as causes; nothing flows back.
3. **"The Pi started again" is one Pi fact:** the Pi stating a new boot. It ends a reboot, an install's restart and the Update wall's rejoin alike.

> **Q2 · general guidance.** Where should a reboot's progress end?
>
> | | Gives | Costs | You would see |
> |---|---|---|---|
> | **At the Pi** (recommended) | a Pi with Frames and one without read the same; a reboot never "fails" because a screen is off | one glance more to see the photo app and Frames are back | Reboot: Asked → Pi accepted → Pi started again; the photo app's and each Frame's own word below |
> | Carry on to the photo app | one line answers "is my wall back" | the last step is the photo app's, not the Pi's | … → Pi started again → photo app showing |
>
> Your answer sets the reboot's last step. Today it ends "Showing again", read from the Frames.

## Costs and deferrals

- **Costs:** the Pi's own verdict on the Pi, apart from its HDMI ports, is new work on the Pi; Home Assistant's install call and its device's kind stop saying "Player", so Galleria updates with this delivery.
- **Home Assistant devices keep their identity:** each Pi's device key stays as it is; only its shown name and kind change. Renaming the key would orphan your Home Assistant devices and any automation using them.
- **Gives up:** a report's age leaves the Pi's chip for Details; the reboot no longer says "Showing again" by itself (Q2).
- **Deferred:** the Pi's hardware model ("Raspberry Pi 5"): no goal here needs it; a name you give a Pi, as you name Frames.
- **Not planned:** Central judging a Pi's or the photo app's health; any Pi, app or Display state taken from a Frame.

## What happens next

The next gate is the system layer: the public interfaces for the Pi name, the Pi's boot, the Pi's and photo app's verdicts and the re-keyed records, with the tracer bullet and two alternative shapes. Its size is set there.

> **Q3 · general guidance.** Which of Central's records should this delivery re-cut?
>
> | | Gives | Costs | You would see |
> |---|---|---|---|
> | A: words and names only | one Pi name, each layer's words, "Pi started again", the Display from its own line | Central's records still hang the Pi's ports off the photo app; the next feature may leak again | the right words; the same records behind them |
> | B: A, plus the Pi's and photo app's own verdicts | one judge per domain; a Pi with no screen has health | Central's records unchanged | as A, and every Pi's health shown |
> | **C: B, plus HDMI ports, bindings and retirement belong to the Pi** (recommended) | G1's data-model half fixed at its cause; one retire stamp | a wide change across Central's fleet and Frame code and the console | as B; nothing changes on screen beyond it |
>
> Your answer sets the delivery's scope. A "yes" to Q1 makes C due sooner or later.

---
*History: 2026-12-10 first draft; same day, revised after review: judges moved to where facts live, G1 re-answered, mechanism moved to working state.*
