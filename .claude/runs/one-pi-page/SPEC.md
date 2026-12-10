# One Pi page: build spec

Run: one-pi-page · branch `feat/one-pi-page` (on `origin/main` f52c8d82) · code architect, 2026-12-09,
revised the same day against the adversarial review (§11).
Inputs: the system architect's technical end state and the UX designer's UX spec (both in the run's
brief). This page merges them. Where they disagree, §2 decides in one line. Implementers read
§1–§4, then their own slice in §5. Frozen means frozen: a slice that cannot keep to its page
appends to `.claude/errata.md` and stops.

The pure interfaces are committed as compiling stubs (no bodies): `domain/reboot.ts`,
`domain/equipment.ts`, and the `Ended` type in `patterns/save-dialog.tsx`. The stubs' values are
ambient `declare`s exported by one `export { … }` list at the file's end (the console's import scan,
`tests/test_console_routes_r4.py`, reads no `export declare`); the code blocks below show them as
`export declare` for reading. A slice replaces each `declare` with an `export function`/`export
const` and its body, drops the name from the list, and keeps the signature; a signature it cannot
keep is an erratum. Nothing imports a stub before its slice lands.

**Goals, and the slice that delivers each**

| Goal (from the brief) | Delivered by |
|---|---|
| One Pi page, catalog only, holding everything done to one Pi | S1 (Reboot, Restart app, Reboots), S3 (HDMI ports, Software, Connection, Danger zone) |
| `PlayerPage.jsx`, `PlayerCommands.jsx`, the `players` route and their CSS deleted, no alias | S1 (`PlayerCommands.jsx`, `useSendDialog.js`), S3 (the rest) |
| Confirms go through `ui/dialog` | S2 (`SaveDialog` grows `Ended`, `ready`, `finalFocus`; the Frame page's Disconnect), S1 (Reboot already on it), S3 (Retire, Disconnect every Frame) |
| Bind, Identify and Reboot progress words: one home each in `src/domain` | S2 (`domain/hdmi-port.tsx`), S1 (`domain/reboot.ts`) |
| Needs-attention leftovers deleted | S3 |
| Every action the two pages offer today exists exactly once | §1.4 table; S3's browser journey |
| A major simplification of how Pi hardware is managed (the owner's words, 2026-12-09, in the run's request) | §1.4: one page per Pi, each setting changed in one place (DL P1); S3 |
| Docs follow | S4 |

---

## 1. End state

### 1.1 The page

One page, `pages/pi-page.tsx` (`PiPage`), at `#/hardware/<device-id>`. It is a T3 Object page
**without tabs**: a Pi is one concern with seven short sections, and tabs would hide the danger zone
and the actions on a phone. Every section is a `ui/section` `Section` (its own error boundary).
`#/players/<device-id>` is not a route. The Pi's name is the page's `h1` (the hardware route's
`ownsHeading` for an id; `PiHeader` passes `level={1}`), so the shell draws no "Hardware" heading
above it.

One name for one Pi, everywhere: **"Pi 3f2a9c"** (`players.js` `playerName`: "Pi " and the last six
of its serial, or "Pi <device id>" without one). The heading, every dialog title, the progress title
and `PiAsk.pi` on Home and on the Pi page all read it (§2 D18).

Desktop (≥ 768 px):

```
‹ All Pis
Pi 3f2a9c                                         ← h1
● 71 °C · hot                                     ← EntityHeader `status`: the host verdict (hostVerdict)
Standing: Feeds 2 Frames                          ← players.js standingLabel, owner words (§2 D19)
Feeds: Living room left, Hall                     ← OwnerLinks to each Frame's page (its Overview)
[Restart app] [Reboot the Pi]                     ← EntityHeader `actions`; Restart only when it feeds a Frame

┌ Rebooting Pi 3f2a9c ────────────────────────────────────────────────────┐  only while this Pi
│ ✓ Requested 21:05  ✓ Accepted by the Pi 21:05  ● Showing again          │  has an ask in the
└──────────────────────────────────────────────────────────────── [Close] ┘  store (PiProgress)

HDMI PORTS
┌ HDMI 1 ──────────────────────────────────────────────────────────────────┐  each row a named
│ Display connected, 2560 × 1440                                           │  group ("HDMI 1")
│ Feeds Living room left  [● Showing]                                      │
│ The photo app lost this HDMI port at 21:04; its Scenes carry on.         │  (only when Central has one)
│ Details ›  Display at enrollment · the interruption's evidence           │
├ HDMI 2 ──────────────────────────────────────────────────────────────────┤
│ Display connected, 1920 × 1080                                           │
│ No Frame yet                                               [Identify]    │
│ Connect it from a Frame's Hardware tab: Wall ›                           │  (LinkToOwner, DL P1)
├ HDMI 2 ──────────────────────────────────────────────────────────────────┤
│ No display connected                                       [Identify]    │  disabled, described:
│                                    "Connect a display and restart the photo app"
└──────────────────────────────────────────────────────────────────────────┘
HEALTH       HostHealthPanel: Thermal, Power and throttling, Compute, Storage, Network
LIGHT        PiLight (unchanged; Save sensor, Remove sensor)
SOFTWARE     Version: boots 1.4.2 from its next boot (chosen for this Pi)
             Photo app: last heard 3 min ago
             Details ›  the host's software facts (kernel, base reported, Central's offer) ·
                        the photo app's evidence
             Install another version on Releases ›          (LinkToOwner)
REBOOTS      HistoryList, newest first: "Accepted by the Pi · 21:05 · asked by person:matt"
CONNECTION   Connected to Central for 3 min
             Details ›  the connection's evidence · Host session · Boot · Identifiers (serial,
                        device id, Registry Player id, authority epoch) · Enrollment
DANGER ZONE  feeds ≥ 1 Frame: [Disconnect every Frame…]
                              "Retire is offered once this Pi feeds no Frame."
             feeds none:      [Retire Pi…]
```

Phone (< 768 px): one column; the shell's bottom tabs stay.

```
‹ All Pis
Pi 3f2a9c
● 71 °C · hot
Standing: Feeds 1 Frame · HDMI 2 free
Feeds: Living room left
[Restart app] [Reboot the Pi]      ← the header's actions wrap; every Button is 44 px below md
┌ Rebooting… StepProgress ┐
HDMI PORTS
┌ HDMI 1                   ┐
│ 2560 × 1440              │
│ Feeds Living room left   │
│ [● Showing]              │
└──────────────────────────┘
┌ HDMI 2                   ┐
│ No Frame yet             │
│ [Identify]               │      ← buttons wrap, never scroll sideways
│ Connect it from a Frame… │
└──────────────────────────┘
HEALTH › LIGHT › SOFTWARE › REBOOTS › CONNECTION › DANGER ZONE   (each a full-width Section)
═══ Home · Show now · Schedule · More ═══
```

Every dialog on the page (Reboot, Disconnect every Frame, Retire) is `SaveDialog` on `ui/dialog`, a
centred dialog whose popup never grows past the viewport (`max-h-[calc(100dvh-2rem)]`, its body
scrolls), so its confirm and Close stay reachable at 390 × 844 with the keyboard open.

### 1.2 States

| State | What shows |
|---|---|
| Unknown Pi | `EmptyState` "Pi 3f2a9c is not known to Central." (+ " Boot records are not read yet." until boot facts load) and an All Pis link. As today. |
| Seen at boot, never enrolled | Header ("Standing: Seen at boot, not enrolled"), Reboot the Pi (device known), Health, Reboots, Connection. No Restart app, no HDMI port rows: the section says "The photo app has not reported its HDMI ports yet. It does once the Pi has started." |
| Retired | Header ("Standing: Retired 3 days ago") and Connection's "Not read: this Pi is retired". No actions, nothing read. |
| A section's read failed | That `Section`'s boundary or its own note ("Last read failed …"); the rest stands. |
| Releases not read | Software's version line: "Version: not read (<why>)". |
| An ask in progress | `PiProgress` under the header, from the shared store: an ask started on Home shows here and the reverse. Restart app and Reboot the Pi are disabled while this Pi has an ask that has not ended. |
| Ask failed | `PiProgress`'s ProblemCard: "Not restarted" with Retry; "Not back" with no link (this is the Pi's own page). |

No offline rule is added: the page does not judge reachability. Central's refusal of an ask is worded (§2 D11).

### 1.3 Module ownership (one home per rule)

| Rule | Home | Consumers |
|---|---|---|
| A reboot record's state and its words; the three progress steps; when a sent reboot is back | `domain/reboot.ts` (new, pure, runs under Node like `domain/frame-status.ts`) | `domain/pi-actions.tsx`, `updateWall.js` |
| The start of a Pi's host line in a device read | `nodeRead.js` `hostEpoch` (moved from `fleetCommands.js`; `hostStart` reads it) | `fleetCommands.js`, `updateWall.js`, `domain/pi-actions.tsx` |
| The reboot send rule (target, offer, freeze, refusal, the one POST) and asking a Pi to reboot | `fleetCommands.js` (`askReboot` moves here from `homeCommands.js`; `rebootCommandState` deleted) | `homeCommands.js` (re-exposes `askReboot`), `fleetRoutes.jsx` (hands it to the Pi page), `UpdateWallPage.jsx` |
| Restart app and Reboot as asks of a Pi, their progress and the reboot history view | `domain/pi-actions.tsx` | Home, the Pi page |
| What the console has asked of the Pis (one ask per Pi across pages) | `domain/pi-asks.ts` (re-documented: the console's asks, not Home's) | Home, the Pi page |
| A Pi's name | `players.js` `playerName` ("Pi 3f2a9c") | the Pi page, Home's `PiAsk.pi`, the Hardware list, the Frame page's chooser |
| A Pi's standing in words | `health.js` `playerStanding` (owner words, §2 D19) | `players.js` rows → the Pi header, the Hardware list |
| An entity header's layout: title, status, identity, actions (wrapping), other pages | `patterns/entity-header.tsx` (`status`, `actions` added, DL §4) | `PiHeader`, `FramePageHeader` |
| An equipment answer's shape, the write port, and its fold into a dialog's outcome | `domain/equipment.ts` (new, pure) | `domain/hdmi-port.tsx`, `domain/pi-equipment.tsx` |
| The equipment writes and every non-done answer's words, per verb (§2 D21) | `equipmentApi.js` (exports `equipmentWrites`, the port's one implementation) | `BindingFacet.jsx`, `fleetRoutes.jsx` |
| Bind (choice with its Frame generation, spent by an attempt, a vanished choice announced, "Set its position" after a taken bind), Identify (send, words), Disconnect (request captured at open, dialog, words) | `domain/hdmi-port.tsx` (new) | Frame page › Hardware (`BindingFacet.jsx`, its legacy markup stays); Identify also the Pi page's HDMI ports |
| Where Identify is offered | `players.js` `identifyOffer` (bound → absent; reasons reworded) | `domain/hdmi-port.tsx`, `BindingFacet.jsx` |
| A port row (read-only for the binding) | `domain/hdmi-port.tsx` | the Pi page |
| Retire (typed handle) and Disconnect every Frame (sequence, "K of N disconnected") | `domain/pi-equipment.tsx` (new) | the Pi page |
| A Pi's software: its version, the host's software facts, the photo app | `domain/pi-software.tsx` (new); the host's software facts `domain/host-health.tsx` `HostSoftware` | the Pi page |
| A Pi's connection to Central in words | `domain/bus-link.ts` `piConnection` over `facts.js` `busLinkState` (the judgement `busLinkFact` also renders) | the Pi page (Hardware list keeps `hostsBusLink`) |
| A Pi's node-read facts: host session, boot, identifiers, enrollment | `domain/pi-link.tsx` | the Pi page |
| The one confirm | `patterns/save-dialog.tsx` `SaveDialog` on `ui/dialog` | every dialog above; room lights, paper profiles (unchanged) |
| A history list (titled, newest first, by day; Restore optional) | `patterns/history-list.tsx` | picture and Position histories, `RebootHistory` |
| The Pi page's address | `players.js` `piHref` (replaces `playerPageHref`) | `BindingFacet.jsx`, `pages/frame-page.tsx`, `UpdateWallPage.jsx` |
| An axe run in a browser test | `tests/browser/console_tasks.py` `axe_violations` | the catalog walker, `test_pi_page_browser.py` |

`ConfirmAction.jsx` stays for the Show, Releases and the Wall's `deleteFrameRequest`; only the Pi
page and the Frame page's Disconnect leave it.

### 1.4 Every action, exactly once

| Action | Today | End state | Confirm |
|---|---|---|---|
| Restart app | Home only | Pi page header when the Pi feeds ≥ 1 Frame (per [design §9](../../../docs/operator-console-design.md#9-the-other-pages)); Home unchanged | none; `PiProgress` |
| Reboot the Pi | Hardware Pi page (`RebootSection`, native dialog) + Home | Pi page header + Home, one dialog and one send path | `SaveDialog danger` (Home's, unchanged) |
| Identify | Software page ("Identify Panel") + Frame page ("Identify display") | Pi page port row (a free port) + Frame page chooser, one hook, one word "Identify" | none; the request's sentence (DL B2 as changed, §2 D25) |
| Connect (bind) | Software page (select) + Frame page (radiogroup) | **Frame page › Hardware only** (its one home, DL P1, catalogue #122); a free port row links there | none (as today) |
| Disconnect (unbind) | Frame page only (`ConfirmAction`) | Frame page only, on `DisconnectDialog` | `SaveDialog`, plain (§2 D20) |
| Disconnect every Frame (unbind all) | Software page | Pi page danger zone, when it feeds ≥ 1 Frame (the step before Retire) | `SaveDialog danger`, ends in "K of N disconnected" |
| Retire | Hardware Pi page (`ConfirmAction`, typed) | Pi page danger zone, when it feeds none | `SaveDialog danger`, `ready` until the handle is typed |
| Save sensor (add, rename), Remove sensor | Hardware Pi page › Light | Pi page › Light (unchanged `PiLight`) | `SaveDialog` / `RemoveDialog` (unchanged) |
| Every reported metric (a disclosure, not a write) | Hardware Pi page › Health | Pi page › Health (unchanged) | — |
| Install | Releases | Releases (unchanged); the Pi page's Software links there | — |

### 1.5 What the page reads (no new Central read)

| Read | Source |
|---|---|
| Inventory, runtime, Home's `FrameStatus` | the shell's `snapshot`; chips by `frameStatusIn` + `frameChip` |
| Output interruption per bound port | `health.js` `interruptionFor` (its only home: kept) |
| Node read (reboot records, boot claims, host line, layers) | `useNodeDevice(deviceId)` (the page's) |
| Reboot progress | `PiProgress`'s own `useNodeDevice` at 2 s while a reboot is in progress (§2 D13) |
| Restart progress | `RestartProgress`'s own polled read (unchanged) |
| Host verdict, host health, connection | the shell's `hosts` |
| Lights | `useLightRead` (unchanged) |
| This Pi's version | `releases.js` `useReleaseRead` (the Releases page's read of `GET /v1/operator/releases`), called by the route's host component `PiRoute` in `fleetRoutes.jsx` and handed in; the page picks its row by `piVersion` |

**Finding (not designed in):** Central's "may this Pi be asked?" exists only per Frame
(`frame_status/policy.py`). An unbound Pi has no `can`. The page offers Reboot the Pi on any known
Pi that is not retired, and words Central's refusal. It offers Restart app only on a Pi that feeds
≥ 1 Frame: Central's restart reaches its last step only when the Player reports a Frame showing
(`central/fleet/app_restart.py`), so on a Pi that feeds none every restart would end "Not
restarted: … did not report a picture in time" (DL P4). A Pi-level offer, or a Frame-less finish for
the restart, would be a Central change.

**Finding (not designed in):** Health's and Light's reused facts name their sources ("Host Management
reported eth0 up") outside Details, which DL §7 forbids. The words come from `facts.js` and
`hostHealth.js`, shared by every page; rewording them is a console-wide copy change, outside this
delivery. S3's word scan therefore skips the Health and Light regions (§5 S3 criterion 14).

---

## 2. Where the two designs disagreed, decided

| # | Question | Architect | UX designer | Decision, and why |
|---|---|---|---|---|
| D1 | Header actions | a Reboot section | Restart and Reboot in the header | **Header.** The page's first question is "is this box fine, and what do I do to it". |
| D2 | How the header carries them | — | `EntityHeader` grows `status`, `actions`, a phone overflow `Menu` | **`EntityHeader` grows `status` and `actions` (DL §4's planned change), no `Menu`**: the header lays them out once for every T3 page (`PiHeader`, `FramePageHeader`); two buttons wrap at 390 px, so a Menu would add a tap for nothing. S4 changes T3's phone line to say so. |
| D3 | Reboot history | keep | drop | **Keep**, as its own Section "Reboots" on `HistoryList` (rows without Restore). It is the only place a reboot asked from another tab or by Update the wall shows: everyday information, not evidence. |
| D4 | Output interruption per port | keep | drop (the chip judges) | **Keep**, as one plain sentence on the row with the evidence under Details. Central's status table has no row for it; the Pi page is its only home (`test_output_interruption_browser.py`). |
| D5 | Readiness per port | keep (`readinessView`) | drop | **Drop.** It is the Frame's concern and has two homes already (Home's problems, Frame Overview); the port's chip and link lead there. |
| D6 | Pi-side Connect | inline Select + Bind | "Connect to a Frame…" → dialog | **Neither: the Frame page › Hardware is the binding's one home** (DL P1, catalogue #122, DL C4 "Pi page lists ports read-only"). A free port row says "Connect it from a Frame's Hardware tab" with a link to the Wall. This removes the Pi-side chooser the Software page had. (Open question 3.) |
| D7 | After a taken bind | "Set its position" call to action | go to Position | **Call to action** on the Frame page (a Button): no surprise navigation. |
| D8 | Per-port Disconnect on the Pi page | no | yes | **No**, by D6's rule: the binding changes on the Frame page; the Pi page's row links there. |
| D9 | Disconnect every Frame placement | danger zone when bound | under Screens when ≥ 2 fed | **Danger zone when the Pi feeds ≥ 1 Frame**, exclusive with Retire and followed by "Retire is offered once this Pi feeds no Frame.": it is the Pi-level step before Retire or a swap, not a binding setting. |
| D10 | Copy of the two asks | — | "Restart photo app", "Reboot Pi…" | **`ACTION_WORDS`** ("Restart app", "Reboot the Pi"), the one home Home's menu uses; changing them is a copy change across Home, out of scope. Every other word is the designer's: HDMI port, Identify, Display, photo app. |
| D11 | Offline Pi disables actions | — | yes | **No.** It would be a second judge of reachability; Central's refusal is worded. S4 changes T3's offline line to say so. |
| D12 | Reboot's "back" for a Pi that feeds no Frame | a host-line start rule | — | **Adopt**: `rebootBackAt` judges "back" by its Frames reporting again when it feeds Frames, else by a new host-line start; the third step reads "Started again". Update the wall judges its own sent reboots by the same function. |
| D13 | Two node polls during a reboot | hand the page's read in | — | **Keep two** (page's 5 s, progress's 2 s, only while a reboot is in progress): handing it in would make Home own a node read per Pi it asks. Cost: one extra GET every 2 s for a few minutes. |
| D14 | Page stories | — | Pages/HardwarePi, nine states | **None.** The page reads the node and light routes itself, which a story cannot serve; its parts are storied in `domain/`, and the page is held by the browser tests (an axe run included) and the PR screenshots. |
| D15 | `Section tone="danger"` | — | used | **Not built**: the danger zone stays a plain `Section` titled "Danger zone", as today. S4 removes the planned `tone` from DL §4 and T3. |
| D16 | Reboot's optional reason field | owner's call | — | **Dropped** pending the owner (Open question 2): Home's dialog has none and sign-in records who asked. A record that carries a reason still shows it under its row's Details. |
| D17 | Facts the old pages showed that the new one does not | — | — | One row each, §2.1. |
| D18 | The Pi's name | "Player …3f2a9c" (`playerName`) | "Pi 3f2a9c" (Home) | **"Pi 3f2a9c"** from `playerName`, reworded once; Home's `PiAsk.pi` is built by it too, so one ask has one name on both pages. |
| D19 | Standing words | "Bound · 1 of 2 outputs free" | — | **Owner words** in `playerStanding`: "Feeds 1 Frame · HDMI 2 free", "Feeds 2 Frames", "Feeds no Frame · enrolled 16 min ago", "Retired 3 days ago"; players.js keeps "Seen at boot, not enrolled". The serial (a claim) moves to Connection › Details. |
| D20 | Disconnect: confirm or Undo (DL §5) | — | — | **A plain (not danger) confirm.** What it loses cannot be put back by reconnecting: the Frame goes dark at once and its Scenes are planned again without it, so what they were showing on it is not resumed. An Undo would rebind with a generation captured before the unbind and race the re-plan. The confirm says it; DL C4 records it (S4). |
| D21 | Equipment answers' words | — | — | `equipmentApi.js` is their home, per verb: bind keeps `BIND_MESSAGES` (its "changed" is "This Frame changed — reload and review its binding."); unbind's changed is `CHANGED_MESSAGE`; every verb's already is `ALREADY_MESSAGE` and unknown `UNKNOWN_MESSAGE`, except Identify's (below); Identify's are reworded to the designer's terms; retire's `RETIRE_MESSAGES` and the sequence's labels are reworded in S3. A done answer carries no words: the success sentence is the domain's (`identifyRequested`, `disconnected`, `BIND_TAKEN`). |
| D22 | Where the Frame links of the Pi page lead | the Software page opened each Frame at "the tab showing its cause" with a focus request (`wall.prepareVisit`) | — | **The Frame page's Overview** (its default tab, which leads with the status and its cause). `wall.prepareVisit` is the Wall's state, which a fleet route never reaches (R4). |
| D23 | Software facts in two places (Health's "Software" group and a Software section) | — | — | **One Software section**: `HostHealthPanel` loses its "Software" group; `HostSoftware` renders it under Software › Details. |
| D24 | Identify on a fed port | disabled with a reason | — | **Absent** (`identifyOffer`: bound → absent): the row's Frame link and chip already say which display it is; a disabled button on every fed port is noise. |
| D25 | Identify's feedback (DL B2: AckBadge, requested → acknowledged) | — | — | **The request's sentence is the whole feedback**: Central serves no acknowledgement of an Identify from the Pi, so an AckBadge could only ever say "requested". S4 changes B2 to say so. |

### 2.1 Facts the old pages showed, kept or dropped (D17)

| Fact (where it was) | End state |
|---|---|
| Reboot dialog: each Frame's live Runs (`PlayerCommands.jsx`) | **Dropped.** Home's dialog names every Frame that goes dark; a reboot changes no Run, so the Runs add nothing to the decision. |
| Reboot dialog: "the Run stays active; no command to other Frames" | **Dropped**, same reason; "Run" and "Actuator" are DL §7 words. |
| Reboot dialog: "On its next boot, Central offers this Player its own version (Releases)" | **Moved**: Software's version line says what it boots next, with the Releases link. |
| Reboot dialog: "The previous request: …" | **Moved**: the Reboots section lists every request with its state. |
| Reboot dialog: the request's reason and command id | **Moved**: each Reboots row's Details (Requested, Answered, Asked by, Reason when served, Command). |
| "Not delivered … at <time>; its next boot is offered its version" | **Split**: the row's answered time stays; the next boot's version is Software's line. |
| History: command id and reason | **Kept** under the row's Details (above). |
| "Reboot unavailable: <reason>" before the press | **Moved to the press**: the dialog's confirm answers the same words (`rebootRequest`'s refusal, one judge); the button is not pre-judged (D11). |
| "Panel pixels: no layer observes them" | **Dropped**: the page claims no pixels anywhere (DL P4), so there is nothing to qualify. |
| "Retire is offered once this Pi drives no Frame" (a bound Pi's danger zone) | **Kept**, reworded "Retire is offered once this Pi feeds no Frame." under Disconnect every Frame. |
| "Panel at enrollment" with its age (Software page) | **Kept** as `PortView.enrolled`, under the row's Details. |
| The interruption fact with its receipt | **Kept**: the sentence on the row, the fact (`interruptionFor`) under the row's Details. |
| Serial "(claimed at boot by the box, unverified)" in the header | **Moved** to Connection › Details › Identifiers. |
| Health's "Software" group (kernel, base, Central's offer) | **Moved** to Software › Details (D23). |
| Readiness per port | **Dropped** (D5). |
| The Pi-side bind chooser and its "No unbound frames" line | **Dropped** (D6): the Frame page binds. |

---

## 3. Deletion list (no alias, no shim)

| Delete | Slice |
|---|---|
| `PlayerCommands.jsx`, `useSendDialog.js` (only importer: `PlayerCommands`) | S1 |
| `sendOutcome.js` `RESEND_LABEL` | S1 |
| `fleetCommands.js` `rebootCommandState`, `hostEpoch` (moved to `nodeRead.js`), the `CommandState` typedef, `FrozenRebootRequest.previous` and `.frames`, `rebootRequest`'s `snapshot` and `playerId` | S1 |
| `homeCommands.js` `askReboot` body (re-exposes `fleetCommands.askReboot`) | S1 |
| `pi-actions.tsx` `rebootSteps`, `REBOOT_STEPS`, `RebootRecord` (moved to `domain/reboot.ts`); `RebootProgressProps.snapshot` | S1 |
| `updateWall.js`'s own "back" comparison (`start !== sent.request.hostEpoch`) | S1 |
| `pages/hardware-pi-page.tsx` → renamed `pages/pi-page.tsx`; `HardwarePiPage` → `PiPage` | S1 |
| CSS: `player__reboot`, `player__reason` and any other class the orphan test then names | S1 |
| `ConfirmAction.jsx` `unbindRequest` | S2 |
| `PlayerPage.jsx` (with its Pi-side bind chooser) | S3 |
| `ConfirmAction.jsx` `retireRequest`, `unbindAllRequest`, the typed-handle support and the `summary` state with `results` (no user left) | S3 |
| `players.js` `playerPageHref` (→ `piHref`) | S3 |
| `PiHeader` prop `on` and its cross-link; stories `OnSoftware` and `OnHardware` with their four baselines `catalog-baselines/domain-piheader--on-{software,hardware}.{dark,light}.png`; `WithSerial`'s two baselines change (no cross-link, the new name) | S3 |
| `HostHealthPanel`'s "Software" group (moved to `HostSoftware`) | S3 |
| `fleetRoutes.jsx` `players` entry and `PlayerPage` import; the `wall` prop it used | S3 |
| `routes.js` `players` section, its typedef member, `INSTANCE_ONLY`, its parse rule; doc lines 24–29 | S3 |
| `routeSamples.json` `fleet.players` | S3 |
| `useSnapshot.js` `readHealth`'s `scheduler` and `steps` fields, `STALLED`, the typedef fields and the "attention strip" doc lines (548–560); the step names stay inside `reason` | S3 |
| `hostHealth.js` `incidentSeverity` and its "attention strip" comment (653) | S3 |
| Stale "attention strip" comments: `wallState.js:37`, `tests/test_console_routes_r4.py:106` | S3 |
| CSS: every `player__*`, `roster__*`, `confirm__*` class the orphan test names once the above are gone (not `.player`, `player__state`, `player__command(s)`, `player__read-time`, `roster__note`, `roster__empty`, `roster__status-line`, the `confirm__*` `ConfirmAction` still renders, nor `.why-*`: Releases, Update the wall, `ConfirmAction`, `MediaPipeline.jsx` and `RunsRegion.jsx` still use them) | S3 |
| `tests/browser/console_tasks.py` `open_player` and the `"players"` label | S3 |
| Pi-side bind tests with no Frame-side meaning left: `test_output_first_bind_opens_the_frame`, `test_a_player_page_bind_carries_the_generation_captured_on_selection`, `test_a_player_page_pick_whose_frame_is_bound_elsewhere_is_dropped_and_announced`, `test_a_free_output_says_when_there_are_no_unbound_frames` (their rules are held Frame-side: S2 criteria 6, 7) | S3 |

Where the brief was wrong (reported, not followed): not all `.player_`/`.roster_`/`.confirm_` CSS
can go (Releases, Update the wall and `ConfirmAction` still render some); `.why-` rules are not
orphans; `ConfirmAction.jsx` stays (Show, Releases, the Wall's delete); Install's home is Releases
(the owner's answer of 2026-10-16, design §9), so the Pi page links to it (Open question 1).

---

## 4. Shared rules for every slice

- **Checks (each slice, green alone).** `PATH=$HOME/.nvm/versions/node/v22.23.2/bin:$PATH npm --prefix central/console run typecheck` and `run lint`; `.venv/bin/python -m ruff check .`; `.venv/bin/lint-imports`; the slice's touched Python tests (`.venv/bin/python -m pytest -q <files> -n 4`); its touched browser tests (`docker compose -f tests/integration/compose.test-database.yml up -d --wait`, `npm --prefix central/console ci && npm --prefix central/console run build`, `PHOTO_WALL_BROWSER_TESTS=1 .venv/bin/python scripts/test_local.py -q <files> -n 4 --browser chromium`); its catalog baselines: `python3 scripts/catalog_baselines.py -k "<its stories>"` (Docker, pinned Playwright image; Docker storage is on /Volumes/Dock). Large scratch (`--basetemp`, `TMPDIR`, `UV_CACHE_DIR`) under `/Volumes/Dock`, never the internal disk. `uv sync --frozen`; revert `uv.lock` if anything rewrites it.
- **One worktree per concurrent slice.** Typecheck, lint and `test_console_routes_r4.py`'s esbuild graph read the whole console, so two slices in one checkout see each other's half-written files. S1 and S2 each run in their own worktree (under `/Volumes/Dock`, off the branch tip), with its own `dist/` and `storybook-static/` and its own `uv sync --frozen`.
- **Land step (serialised).** In the slice's worktree: rebase on `origin/feat/one-pi-page`, run the slice's checks again on the clean rebased tree (`git status --porcelain` empty but for the slice's own commits), then `git push origin HEAD:feat/one-pi-page`. One slice lands at a time (S1 first when both are ready); a rejected push re-runs the step. Commit with `git add -- <owned> && git commit -m '<msg>' -- <owned>`, a Conventional Commit ending with the trailer the brief gives.
- **Imports.** A page or domain module imports from outside the catalog only `PAGE_IMPORTS` (`tests/test_console_routes_r4.py`); no new entry is declared. Writes and reads a page may not import reach it as ports or values handed in by the route (`fleetRoutes.jsx`) or the legacy host (Home's `homeCommands` precedent).
- **Words.** No forbidden word (DL §7) outside Details in any string the Pi page renders, reused helpers included, except inside the Health and Light regions (§1.5's finding). Buttons are verb + object; "…" only where a dialog follows; a confirm repeats verb and object ("Retire Pi 3f2a9c", "Disconnect 2 Frames").
- **Focus.** Every dialog whose opener can vanish with its own write's re-render names its `finalFocus`, and a browser assertion holds it.

---

## 5. Slices

Order: S1 ∥ S2 (tracer and the shared confirm; disjoint files, separate worktrees), then S3
(depends on both), then S4 (docs; may start once S3's page is frozen, lands after S3). Reason:
`domain/reboot.ts`, `EntityHeader`'s new props and `SaveDialog`'s new outcomes are the packages S3
imports; the tracer proves the riskiest seam (one ask store and one send path across two pages, the
old Reboot section deleted) first.

### S1 (tracer). Reboot and Restart app on the Pi page; Reboot's words in one home

**Delivers:** the Pi page's header offers Restart app and Reboot the Pi through Home's flow and
the shared ask store, laid out by `EntityHeader`'s new `status` and `actions`; the reboots Central
recorded read in one set of words, as their own Section on `HistoryList`; Update the wall judges a
sent reboot back by the same rule; the old Reboot section, its dialog and its hook are gone.

**Owned files**

- `central/console/src/domain/reboot.ts` (stub committed; S1 writes the bodies)
- new `central/console/src/domain/pi-actions.stories.tsx` (stories: `Domain/RebootHistory`)
- `central/console/src/domain/pi-actions.tsx`, `central/console/src/domain/pi-asks.ts`
- `central/console/src/domain/pi-header.tsx` (adds `verdict`, `actions`; S3 removes `on`)
- `central/console/src/patterns/entity-header.tsx`, `central/console/src/patterns/entity-header.stories.tsx`
- `central/console/src/patterns/history-list.tsx` (Restore optional)
- `central/console/src/pages/frame-page-header.tsx` (its chip passed as `status`)
- `central/console/src/nodeRead.js` (`hostEpoch` moves in)
- `central/console/src/fleetCommands.js`, `central/console/src/homeCommands.js`
- `central/console/src/updateWall.js`, `central/console/src/UpdateWallPage.jsx` (one call)
- `central/console/src/pages/hardware-pi-page.tsx` → `central/console/src/pages/pi-page.tsx` (git mv)
- `central/console/src/pages/home-page.tsx` (props it passes `PiProgress`; `usePiAsks` change)
- `central/console/src/fleetRoutes.jsx` (the hardware entry only: import, `refresh`, `askReboot`)
- delete `central/console/src/PlayerCommands.jsx`, `central/console/src/useSendDialog.js`
- `central/console/src/sendOutcome.js`, `central/console/src/index.css`
- new `tests/test_console_reboot.py`
- `tests/test_console_fleet_commands.py`, `tests/test_console_update_wall.py`, `tests/test_console_routes_r4.py`
- `tests/browser/test_player_page_browser.py` (reboot cases, lines ~369–580 and their helpers), `tests/browser/capture_reboot_evidence.py`
- `tests/browser/test_host_health_browser.py` (the section order at ~390 only)
- `tests/browser/test_hardware_browser.py` (the reboot half, ~129–135 only)
- new browser module `tests/browser/test_pi_asks_browser.py`
- `tests/browser/catalog-baselines/domain-reboothistory--*.{dark,light}.png` (new), `tests/browser/catalog-baselines/patterns-entityheader--*.{dark,light}.png` (`full` re-rendered, `with-status-and-actions` new)

**Frozen interface**

```ts
// domain/reboot.ts — pure, erasable TypeScript; imports name their files' extensions (as frame-status.ts).
// Committed as `declare` stubs; S1 writes the bodies.
import type { FrameStatus } from "../generated/contract.ts";
import type { ProgressStepView } from "../patterns/step-progress.tsx";

/** One reboot request as Central's device read lists it (`reboot_commands`, newest first). */
export interface RebootRecord {
  command_id: string;
  requested_at: number;
  /** true: the Pi accepted; false: not delivered (no connection, or no answer); null: not yet answered. */
  delivered: boolean | null;
  answered_at: number | null;
  /** Central's queue still holds it; anything but `false` counts as outstanding. */
  outstanding?: boolean;
  reason?: string;
  by?: string;
}

export type RebootState = "requested" | "accepted" | "not-delivered" | "outcome-unknown";

/** A record's state, from Central's record alone (no clock): delivered true → accepted,
 *  false → not-delivered, null and outstanding → requested, null and off the queue → outcome-unknown. */
export declare function rebootState(record: RebootRecord): RebootState;

/** The one wording of each state: the Reboots section, Update the wall's rows and the step notes. Frozen text:
 *  requested:         "Requested · delivery unknown"
 *  accepted:          "Accepted by the Pi"
 *  not-delivered:     "Not delivered: the Pi had no connection to Central or did not answer"
 *  outcome-unknown:   "Outcome unknown: Central no longer holds it and recorded no answer" */
export declare const REBOOT_WORDS: Readonly<Record<RebootState, string>>;

/** What a Pi's coming back is judged by. */
export type RebootBack =
  /** It feeds Frames: back once every one reports again after having been seen not reporting. */
  | { feeds: "frames"; seenDown: boolean; statuses: readonly (FrameStatus | null)[] }
  /** It feeds none (or the caller judges by the host line, as Update the wall does): back once its
   *  host line is on a later start than when the reboot was sent. */
  | { feeds: "none"; sentEpoch: string | null; epochNow: string | null; readAt: number | null };

/** When the Pi was back, on Central's clock (seconds), or null. Frames: the latest `since` of
 *  their statuses; none: `readAt` of the read on a new start (null when `readAt` is null but the
 *  start is new: callers that only need "is it back" test `!== null` and pass a read time). */
export declare function rebootBackAt(back: RebootBack): number | null;

/** A reboot's three steps for `StepProgress`: "Requested", "Accepted by the Pi", then "Showing
 *  again" (feeds "frames") or "Started again" (feeds "none"). The third fails once `readAt` passes
 *  `requested_at + CONSTANTS.REBOOT_ALLOWED_SECONDS` with no `back`. `readAt` is Central's clock. */
export declare function rebootSteps(record: RebootRecord | null, back: number | null, readAt: number | null,
  feeds: "frames" | "none"): ProgressStepView[];
```

```js
// nodeRead.js — changes only
/** The start of the box's host line in a device read (its `host.epoch`), or null. The one home
 *  (moved from fleetCommands.js); `hostStart` reads it. */
export function hostEpoch(read) {}
```

```ts
// domain/pi-asks.ts — changes only
export interface PiAsk {
  // …every existing field…
  /** A reboot: the host line's start the sent request was frozen with (fleetCommands.js
   *  `FrozenRebootRequest.hostEpoch`, answered by `AskReboot`), null before sending or when not
   *  served. Tells a Pi that feeds no Frame is back. */
  hostEpoch: string | null;
}
export type NewAsk = Omit<PiAsk, "requestId" | "phase" | "refused" | "seenDown" | "restart" | "hostEpoch">;
// piAsks.update(requestId, change: Partial<Pick<PiAsk, "phase" | "refused" | "seenDown" | "restart" | "hostEpoch">>): void
/** The console's asks of the Pis, read as the store changes. The page that reads them drops, when
 *  it goes, a reboot whose dialog was never answered (`dropUnsent`). Home and the Pi page.
 *  `PiAsk.pi` is always `players.js` `playerName` of the Pi (S1: the Pi page passes its row's
 *  `name`; S3 rewords `playerName` and Home builds `pi` with it). */
export function usePiAsks(): readonly PiAsk[];
```

```ts
// domain/pi-actions.tsx — changes only
/** What Central answered a reboot request: taken, with the host-line start it was frozen with;
 *  or why not, in words. */
export type RebootAnswer = { refused: string } | { taken: true; hostEpoch: string | null };

/** Ask a Pi to reboot through the fleet's one send path (fleetCommands.js `askReboot`). */
export type AskReboot = (request: { deviceId: string; requestId: string; node: NodeRead }) => Promise<RebootAnswer>;

export interface RebootProgressProps extends PiProgressProps {
  /** The status Central serves for each of the Pi's Frames now (empty: it feeds none). */
  statuses: readonly (FrameStatus | null)[];
  /** The Pi's own page, for a reboot that did not come back; null on that page itself (no link). */
  piHref: string | null;
  askReboot: AskReboot;
}                                   // `snapshot` is removed
export function PiProgress(props: RebootProgressProps): React.JSX.Element;

export interface RebootHistoryProps {
  /** The node read's `reboot_commands`, newest first; null while not read. */
  records: readonly RebootRecord[] | null;
  /** Why there is no read (nodeRead.js `nodeUnknown`), shown while `records` is null. */
  unread: string | null;
  /** A read in flight with nothing read yet: the list's skeleton. */
  busy: boolean;
}
/** Every reboot Central recorded for this Pi, as a `HistoryList` titled "Reboots" (its own Section),
 *  grouped by day, newest first. Each row: time requested; `what` = REBOOT_WORDS[rebootState(r)];
 *  summary "asked by <by>" and "answered <time>" when served; Details: Requested, Answered,
 *  Asked by, Reason (when served), Command (the id). No Restore. Empty: "No reboot recorded for
 *  this Pi."; unread: its words as the list's problem. */
export function RebootHistory(props: RebootHistoryProps): React.JSX.Element;
```

```ts
// patterns/history-list.tsx — changes only (existing callers and baselines unchanged)
export interface HistoryRow {
  // …existing…
  /** Absent: the history has no Restore (a record of requests, not of settings). */
  restore?: { disabled: boolean; reason?: string; link?: { text: string; href: string } };
}
export interface HistoryListProps {
  // …existing…
  /** Both absent when no row has a `restore`. */
  restoring?: string | null;
  onRestore?: (id: string) => void;
}
```

```ts
// patterns/entity-header.tsx — changes only (DL §4's planned change; no Menu)
export interface EntityHeaderProps {
  // …existing…
  /** The entity's one status, drawn by HealthBadge right under the title; absent: none. */
  status?: Verdict | null;
  /** Its two or three header actions (Buttons), laid out by the header in an Inline that wraps,
   *  after the identity facts; never moved to a menu on a phone. */
  actions?: React.ReactNode;
}
// FramePageHeader passes its chip's verdict as `status` (its baselines must not change).
```

```ts
// domain/pi-header.tsx — S1's change
export interface PiHeaderProps {
  row: PlayerRow;
  headingRef?: React.Ref<HTMLHeadingElement>;
  on?: "players" | "hardware";       // removed in S3
  /** The Pi's host verdict (`hostVerdict(judgeHost(hosts, deviceId).health)`), null with no host read. */
  verdict?: Verdict | null;
  /** The header's actions (EntityHeader `actions`). */
  actions?: React.ReactNode;
  /** The page's own lines after the Pi's identity: "Feeds:" links. */
  children?: React.ReactNode;
}
```

```js
// fleetCommands.js — changes only
/** @typedef {{body: RebootBody, hostEpoch: string|null, retryUntil: number}} FrozenRebootRequest */

/**
 * @param {RebootTarget} target
 * @param {Array<object>|null} commands the read's `reboot_commands`
 * @param {number|null} readAt
 * @param {{commandId: string, reason?: string, held?: FrozenRebootRequest|null}} options
 * @returns {FrozenRebootRequest|{refused: string}}   hostEpoch from nodeRead.js `hostEpoch`
 */
export function rebootRequest(target, commands, readAt, { commandId, reason = "", held = null }) {}

/**
 * Ask a Pi to reboot (domain/pi-actions.tsx `AskReboot`): build the request from `node.latest()`
 * with `requestId` as its command id and send it through `sendReboot`. The same `requestId`
 * pressed again re-sends the body frozen at its first press while that press's outcome is unknown
 * (`heldReboot` keeps it; module memory beside `rebootsInFlight`), so Central answers "already";
 * any other outcome forgets it. Taken: `{taken: true, hostEpoch}` of the request sent; else
 * `{refused: <words>}`.
 *
 * @param {{deviceId: string, requestId: string, node: {latest: () => import("./nodeRead.js").NodeDevice}}} request
 * @returns {Promise<{refused: string}|{taken: true, hostEpoch: string|null}>}
 */
export async function askReboot({ deviceId, requestId, node }) {}
// homeCommands.js: `askReboot` is fleetCommands.js `askReboot`, re-exposed (no body of its own).
// updateWall.js `keepRow`: booted = rebootBackAt({feeds: "none", sentEpoch: sent.request.hostEpoch,
//   epochNow: hostEpoch(node.read), readAt: node.read.read_at}) !== null.
```

```ts
// pages/pi-page.tsx (S1's surface; S3 extends it)
export interface PiPageProps {
  deviceId: string;
  snapshot: object | null;
  bootFacts: { unavailable?: boolean; loaded?: boolean; devices?: Map<string, object> } | null;
  hosts: HostsRead | null;
  /** Read the snapshot again now (the shell's `refresh`). */
  refresh: () => Promise<unknown>;
  askReboot: AskReboot;
}
export function PiPage(props: PiPageProps): React.JSX.Element;
```

Page behaviour in S1: `PiHeader` gets `verdict` and `actions` = [Restart app] (enrolled, not
retired, feeds ≥ 1 Frame) [Reboot the Pi] (known, not retired), labelled by `ACTION_WORDS`,
disabled while this Pi has an ask that has not ended; a press calls `piAsks.begin` with
`pi: row.name` and the Pi's Frames (ids and names from the snapshot). Under the header,
`PiProgress` for this device's ask (`piHref={null}`, `statuses` by `frameStatusIn`,
`onChanged` = `refresh` + `node.refresh`). The "Reboot" section is gone; `RebootHistory` is its own
Section "Reboots" after Light. `RebootProgress` stores the answer's `hostEpoch` with
`phase: "waiting"` when the send is taken, and judges back with `rebootBackAt` (`feeds: "none"` when
`ask.frameIds` is empty, `epochNow` = `hostEpoch(node.read)`).

**Acceptance criteria → mutation probe**

1. One wording: `REBOOT_WORDS` is the only text for a record's state. `rebootCommandState` does not exist; `updateWall.js` and `RebootHistory` read `REBOOT_WORDS[rebootState(r)]`. — *Probe:* change `REBOOT_WORDS["not-delivered"]`; `test_console_reboot.py`, `test_console_update_wall.py` and the Reboots browser case fail.
2. `rebootState` covers the four records (delivered true/false; null outstanding; null `outstanding: false`). — *Probe:* return "requested" for `outstanding: false`; `test_console_reboot.py` fails.
3. A Pi that feeds no Frame completes its reboot by a new host-line start ("Started again" done), never fails at the deadline for want of Frames. — *Probe:* make `rebootBackAt` ignore `feeds: "none"`; `test_console_reboot.py`'s unbound case fails.
4. One rule for "back": `updateWall.js` judges a sent reboot by `rebootBackAt`, and `hostEpoch` has one definition (`nodeRead.js`). — *Probe:* restore the inline `start !== sent.request.hostEpoch` in `updateWall.js` with `rebootBackAt` made to require `readAt` ≥ the sent time; `test_console_update_wall.py`'s booted case, now driven through `rebootBackAt` with a stub read, fails; a second `hostEpoch` export fails the new source scan in `test_console_reboot.py`.
5. The Pi page's Reboot the Pi opens Home's dialog (`Reboot <pi>?`, confirm "Reboot the Pi") and, once confirmed, shows the three steps; the request reaches Central once. — *Probe:* drop the `piAsks.begin` call on the page; `test_pi_asks_browser.py` fails.
6. A lost answer, confirmed again, re-sends the identical body (Central answers "already"). — *Probe:* make `askReboot` build a new request on every press; `test_player_page_browser.py` "a lost answer is retried with the identical body" (rewritten) fails.
7. A double click on the dialog's confirm sends one POST. — *Probe:* remove the `rebootsInFlight` guard; the double-click case fails.
8. One ask per Pi across pages: a reboot or restart started on Home shows its progress on the Pi page and the reverse, and the Pi page's buttons are disabled meanwhile. — *Probe:* filter the Pi page's asks by `kind` only; the cross-page case in `test_pi_asks_browser.py` fails.
9. Restart app from the Pi page sends one request and shows its four steps; a Pi that feeds no Frame offers no Restart app. — *Probe:* offer Restart on every enrolled Pi; `test_pi_asks_browser.py`'s unbound case fails.
10. `sendReboot` has one caller outside `fleetCommands.js`: `UpdateWallPage.jsx`; `homeCommands.js` and every page and domain module call none. — *Probe:* call `sendReboot` from `pi-page.tsx`; `test_console_fleet_commands.py`'s caller test fails.
11. `PlayerCommands.jsx` and `useSendDialog.js` do not exist; `LEGACY_MARKUP == {"ConfirmAction.jsx"}`. — *Probe:* restore the `RebootSection` import; the legacy-markup test fails.
12. The Reboots section lists each record with its words, its Details holding the command id; "No reboot recorded for this Pi." when empty. — *Probe:* render `records.slice(1)`; the Reboots browser case fails.
13. `EntityHeader`'s `status` and `actions` leave the Frame header's baselines unchanged and the Pi header's actions wrap at 390 px. — *Probe:* render `status` after `children`; `pages-framepageheader--*` baselines differ.

**Tests that change**

- `tests/test_console_reboot.py` (new): `rebootState`, `REBOOT_WORDS`, `rebootBackAt`, `rebootSteps` under Node (as `test_console_flow.py` runs `frame-status.ts`); a source scan: one `export function hostEpoch` in `src/`.
- `tests/test_console_fleet_commands.py`: the `rebootCommandState` cases (~190–206) move to the new file; the "previous request" case (~313–317) is deleted; `rebootRequest` calls lose `snapshot`/`playerId`; new `askReboot` cases (unknown then same body; done forgets; taken answers the frozen `hostEpoch`); the caller test (~290–311) becomes `callers == ["UpdateWallPage.jsx"]` and asserts `homeCommands.js` names `askReboot` from `fleetCommands.js` and calls no `sendReboot`.
- `tests/test_console_update_wall.py` (~330–332): expectations pass unchanged (the frozen words keep their prefixes); the booted case is driven through `rebootBackAt`.
- `tests/test_console_routes_r4.py`: `LEGACY_MARKUP = {"ConfirmAction.jsx"}`; `pages/hardware-pi-page.tsx` → `pages/pi-page.tsx` (~617); `test_reboot_and_retire_have_one_home…` (~1031) rewritten: the Pi page names `PiProgress`, `RebootHistory`, `retireRequest`, `HostHealthPanel`; `PlayerPage.jsx` names none of them.
- `tests/browser/test_player_page_browser.py`: the reboot cases are rewritten to the header action, Home's dialog and the Reboots section (words above); "a dialog frozen at an older read" becomes "another request outstanding: the confirm answers REBOOT_OUTSTANDING's words and sends nothing" (the request is now frozen at the press).
- `tests/browser/test_host_health_browser.py` (~390): `sections[:2] == ["Health", "Light"]`.
- `tests/browser/test_hardware_browser.py` (~129–135): the header's "Reboot the Pi" opens `Reboot <name>?`; Cancel sends nothing.
- `tests/browser/test_pi_asks_browser.py` (new): criteria 5, 8, 9.
- `tests/browser/capture_reboot_evidence.py`: follows the new flow.
- Home's browser tests for Restart and Reboot pass unchanged.
- **Catalog:** new `Domain/RebootHistory` stories `Empty`, `EachState` (one record per state), `NotRead` → 6 new baselines; `Patterns/EntityHeader` gains `WithStatusAndActions` (2 new), and `Full`'s fixture loses its stale "Software and screens" link and takes the name "Pi a1b2c3" (2 re-rendered). No other baseline changes.

### S2. One confirm; the HDMI port's rules in one home (Frame page migrated)

**Delivers:** `SaveDialog` carries everything `ConfirmAction` gave the Pi and Frame pages (an
ending outcome, a typed-ready confirm, a chosen focus successor) on a dialog that never outgrows a
phone; Bind, Identify and Disconnect are written once in `domain/hdmi-port.tsx`, and the Frame page
› Hardware uses them.

**Owned files**

- `central/console/src/ui/dialog.tsx`, `central/console/src/ui/dialog.stories.tsx`
- `central/console/src/patterns/save-dialog.tsx`, `central/console/src/patterns/save-dialog.stories.tsx`
- `central/console/src/domain/equipment.ts` (stub committed; S2 writes the bodies)
- new `central/console/src/domain/hdmi-port.tsx`, new `central/console/src/domain/hdmi-port.stories.tsx`
- `central/console/src/equipmentApi.js`
- `central/console/src/BindingFacet.jsx`
- `central/console/src/ConfirmAction.jsx` (delete `unbindRequest` only)
- `central/console/src/players.js` (`identifyOffer` only: bound → absent; reasons reworded)
- new `tests/test_console_equipment.py`
- `tests/test_console_wall_facets.py` (~86–87)
- `tests/browser/test_operator_binding_browser.py`: Frame-side cases (~210–240, ~310–428, the Frame-side half of ~454–496, ~531–640); and the Pi-side assertions S2's words break, which S3 later moves to the Pi page: the no-display description (~162), Identify's failure words (~183–190), the bound Identify (~469–472: now absent)
- `tests/browser/catalog-baselines/patterns-savedialog--{ended,typed}.{dark,light}.png`, `tests/browser/catalog-baselines/domain-disconnectdialog--*.{dark,light}.png` (new)

**Frozen interface**

```ts
// ui/dialog.tsx — one prop added; the popup gains `max-h-[calc(100dvh-2rem)] overflow-y-auto`
export interface DialogProps {
  // …existing…
  /** Where focus goes when the dialog closes (Base UI Popup `finalFocus`); default: what opened it.
   *  Called at close, so it can name what the close's own write rendered. */
  finalFocus?: () => HTMLElement | null;
}
```

```ts
// patterns/save-dialog.tsx  (`Ended` committed as a type stub)
/** An answer that ends the dialog: only Close remains, so nothing is ever resent. `each` lists a
 *  sequence's result per item, as a list named `each.label`. */
export interface Ended {
  ended: string;
  each?: { label: string; lines: readonly string[] };
}

/** null: taken, the dialog closes. string: refused, it stays open with the words and the confirm may
 *  be pressed again. Ended: final words in role=status; the confirm is gone, Cancel reads "Close". */
export type Outcome = Promise<string | null | Ended>;

export interface SaveDialogProps {
  title: string;
  action: string;
  danger?: boolean;
  onSave: () => Outcome;
  onClose: () => void;
  /** The confirm waits until true (Retire's typed handle). Default true. */
  ready?: boolean;
  /** As `DialogProps.finalFocus`. */
  finalFocus?: () => HTMLElement | null;
  children: (form: { busy: boolean; edited: () => void }) => ReactNode;
}
export function SaveDialog(props: SaveDialogProps): React.JSX.Element;
// RemoveDialog and useSaveNote: unchanged signatures (`settle` still answers null | string).
```

```ts
// domain/equipment.ts — pure; committed as `declare` stubs
import type { Ended } from "../patterns/save-dialog.tsx";

export type EquipmentOutcome = "done" | "already" | "changed" | "refused" | "unknown";

/** One equipment write's answer (equipmentApi.js). A done answer carries no words (the success
 *  sentence is the caller's); every other carries its verb's words (§2 D21), never empty. */
export type EquipmentAnswer =
  | { outcome: "done" }
  | { outcome: Exclude<EquipmentOutcome, "done">; code: string | null; message: string };

/** The writes a Pi's HDMI port takes (equipmentApi.js `equipmentWrites` is the one implementation). */
export interface PortWrites {
  bind(frameId: string, playerId: string, outputId: string, expectedGeneration: number): Promise<EquipmentAnswer>;
  unbind(frameId: string, expectedGeneration: number): Promise<EquipmentAnswer>;
  identify(playerId: string, outputId: string): Promise<EquipmentAnswer>;
}

/** An answer as a dialog's outcome: done → null; refused → its message (stays open);
 *  already, changed, unknown → `{ ended: message }` (never resent). */
export declare function dialogOutcome(answer: EquipmentAnswer): string | null | Ended;
```

```js
// equipmentApi.js — changes only
// Every function answers domain/equipment.ts `EquipmentAnswer`: done has no `message`; every other
// outcome's words come from its verb's table (§2 D21). Identify's words become:
//   unknown:  "The outcome is unknown. Check the Display before trying again."
//   refused identify_unsupported: "This Pi's photo app does not offer Identify yet."
//   refused 404/409: "This HDMI port changed or the Pi can no longer be asked. Read the page again before trying again."
//   refused other:  "Central refused Identify. Read the page again and try again."
/** The port domain modules write through (domain/equipment.ts `PortWrites`). */
export const equipmentWrites = Object.freeze({ bind, unbind, identify: identifyOutput });
```

```ts
// domain/hdmi-port.tsx — S2's part
export interface BindChoice {
  frameId: string;
  playerId: string;
  outputId: string;
  /** The Frame's generation when chosen; never re-read at send time. */
  generation: number;
  /** The choice in words, for the vanished announcement: "HDMI 1 of Pi 3f2a9c". */
  label: string;
}

export interface UseBindOptions {
  writes: Pick<PortWrites, "bind">;
  refresh: () => Promise<unknown>;
  /** The snapshot the offer is judged on; a new one re-judges the choice. */
  snapshot: object | null;
  /** Whether `snapshot` still offers the choice (the output is still in `bindableOutputs`). */
  offered: (choice: BindChoice, snapshot: object | null) => boolean;
}

export interface Bind {
  choice: BindChoice | null;
  choose(choice: BindChoice | null): void;
  /** Send the choice once; it is spent whatever the answer. Null when taken, else the words. */
  bind(): Promise<string | null>;
  busy: boolean;
  /** The Frame whose bind was taken: its "Set its position" call. Ends at the next `choose` or a
   *  `forget(frameId)` of that Frame. */
  taken: string | null;
  /** The host calls it when a Disconnect of `frameId` is taken (DisconnectDialog `onClose(true)`). */
  forget(frameId: string): void;
  /** "<label> is no longer available. Choose another HDMI port.", when a new snapshot dropped the
   *  choice (never for the choice whose bind is in flight). */
  said: string | null;
}
export function useBind(options: UseBindOptions): Bind;

/** After a taken bind: the note and its call to action (a Button on the Frame page). */
export const BIND_TAKEN = "Connected. Set this Frame's position on its Display.";
export const SET_POSITION = "Set its position";

export interface Identified { outputId: string; tone: "status" | "alert"; text: string }
export interface Identify {
  identify(playerId: string, outputId: string): Promise<void>;
  busy: boolean;
  said: Identified | null;
}
export function useIdentify(options: { writes: Pick<PortWrites, "identify">; refresh: () => Promise<unknown> }): Identify;
/** The button's word; the port goes in a visually hidden suffix. */
export const IDENTIFY = "Identify";
/** "Identify requested for HDMI 1. Check the Display; this request expires in 15 seconds." */
export function identifyRequested(outputId: string): string;

/** Everything a Disconnect says and sends, captured when its dialog opens (never re-read). */
export interface DisconnectRequest {
  frameId: string;
  /** The Frame's name, or "Frame <id>" when it has none. */
  name: string;
  generation: number;
  /** players.js `playerName` ("Pi 3f2a9c" once S3 rewords it). */
  pi: string;
  /** "HDMI 1" (health.js `portName`). */
  port: string;
  /** Scenes live on it now (join.js `liveRunsFor`). */
  scenes: readonly string[];
  /** The Pi's other Frames, planned again too. */
  others: readonly string[];
}
export function disconnectRequest(snapshot: object | null, bootFacts: object | null, frameId: string): DisconnectRequest | null;
/** "<name> is disconnected from its Pi." — the host's status line after a taken Disconnect. */
export function disconnected(request: DisconnectRequest): string;

export interface DisconnectDialogProps {
  request: DisconnectRequest;
  writes: Pick<PortWrites, "unbind">;
  refresh: () => Promise<unknown>;
  /** taken: the write was done (the host says `disconnected(request)`, calls `bind.forget`). */
  onClose: (taken: boolean) => void;
  finalFocus?: () => HTMLElement | null;
}
/** "Disconnect <name> from <pi>?", confirm "Disconnect <name>" (plain, not danger, §2 D20); the
 *  body: it goes dark now on <port>, its Scenes (`scenes`) are planned again without it and do not
 *  resume where they were if it is connected again, and the Pi's other Frames (`others`) are planned
 *  again too; outcomes by `dialogOutcome`. */
export function DisconnectDialog(props: DisconnectDialogProps): React.JSX.Element;
```

`players.js` `identifyOffer`: free → offer; no-display → `{ offer: false, reason: "Connect a
display and restart the photo app" }`; bound → `{ absent: true }` (§2 D24); the rest as today.

`BindingFacet.jsx` keeps its markup and its `chooser__`/`facet__` CSS; it takes `useBind`
(`offered`: the output is still in `bindableOutputs`), `useIdentify`, `DisconnectDialog`
(`finalFocus`: the chooser when rendered, else the "Disconnect from this Pi" button; `onClose(true)`
calls `bind.forget`) and `equipmentWrites`, with `refresh` from `useSnapshot()`. It renders its own
`<p className="chooser__status" role="status">` for `bind.said` and the done line. It no longer
imports `ConfirmAction.jsx` or `useMutate.js`.

**Acceptance criteria → mutation probe**

1. `SaveDialog` ended: after an `Ended`, the confirm is gone, Cancel reads Close, the words are in role=status, `each` renders as a list with its label. — *Probe:* keep the confirm on `Ended`; `test_an_unbind_with_a_stale_generation_is_changed_terminal_and_never_resent` fails.
2. `ready={false}` disables the confirm. — *Probe:* ignore `ready`; the `Patterns/SaveDialog/Typed` baseline (a disabled danger confirm) differs, and in S3 `test_retire_is_enabled_only_by_typing_the_handle` fails.
3. Esc and Cancel are blocked while a Disconnect is in flight, and the dialog stays open. — *Probe:* drop `busy` from `SaveDialog`'s `Dialog`; `test_esc_is_blocked_while_an_unbind_is_in_flight_even_when_repeated` fails.
4. After a taken Disconnect, focus lands on the chooser; with the stale snapshot still bound, on "Disconnect from this Pi". — *Probe:* omit `finalFocus`; the focus assertions at ~551 and ~638 fail.
5. Already, unknown (no answer) and a gateway 5xx end the dialog with their words; no alert. — *Probe:* map `already` to `null` in `dialogOutcome`; `test_an_unbind_that_already_happened_reads_already_done` and `test_console_equipment.py` fail.
6. Bind spends its choice on every attempt and carries the generation captured when chosen. — *Probe:* keep the choice after a refused bind; the stale-generation bind case (~310) fails.
7. A choice the next snapshot no longer offers is cleared and announced once. — *Probe:* drop the `said` announcement; the vanished-choice case (~390) fails.
8. Identify has one word and one sentence in the files S2 owns: "Identify", `identifyRequested`. Neither `BindingFacet.jsx`, `players.js` nor any `domain/` module writes "Identify display", "Identify Panel" or "expires in 15 seconds" outside `hdmi-port.tsx`. (`PlayerPage.jsx` keeps its own until S3 deletes it; S3 widens the scan to all of `src/`.) — *Probe:* write the sentence inline in `BindingFacet.jsx`; `test_console_equipment.py`'s scan fails.
9. Every non-done equipment answer has a non-empty message; a done answer has none. — *Probe:* return `message: ""` for `changed`; `test_console_equipment.py` fails.
10. `ConfirmAction.jsx` exports no `unbindRequest`; `BindingFacet.jsx` imports no `ConfirmAction.jsx`. — *Probe:* restore the import; the scan in `test_console_equipment.py` fails.
11. Bind's own "changed" words survive: a stale-generation bind reads "This Frame changed — reload and review its binding." — *Probe:* answer `CHANGED_MESSAGE` for every verb; `test_operator_binding_browser.py` ~333 fails.
12. After a taken Disconnect, the "Set its position" call does not come back on the Frame page. — *Probe:* drop `forget`; a new Frame-side case (bind, Disconnect, the call is gone) fails.
13. A dialog's confirm and Cancel stay inside a 390 × 844 viewport however tall its body. — *Probe:* drop `max-h-…` from the popup; the `Patterns/SaveDialog/Ended` story at phone size (a long `each`) and the S3 check fail.

**Tests that change**

- `tests/test_console_equipment.py` (new): `dialogOutcome` under Node; `equipmentApi.js` answers per verb (fetch stubbed as the other `test_console_*` modules do); source scans of criteria 8 and 10, scoped to `BindingFacet.jsx`, `players.js` and `domain/`.
- `tests/test_console_wall_facets.py` (~86–87): the no-display reason; the bound case becomes `{"absent": True}`.
- `tests/browser/test_operator_binding_browser.py`: the Frame-side cases above (identify words in the chooser ~487, review and the "Set its position" call ~210, the stale bind ~310, vanished choice ~390, the unbind dialog cases ~531–640 on the Base UI dialog: `page.get_by_role("dialog", name=…)`; `dialog.confirm` selectors go; the new forget case); the Pi-side assertions on S2's words (~162, ~183–190, ~469–472), with the buttons' "Identify Panel" names left as the Software page still renders them.
- **Catalog:** `Patterns/SaveDialog` gains `Ended` (with a long `each`) and `Typed` (`ready={false}`); new `Domain/DisconnectDialog` `Open`, `Ended` → 8 new baselines. `patterns-savedialog--change` and `--remove`, and every `ui-dialog--*` baseline, must not change.

### S3. The one Pi page; the old page, its route and its CSS deleted

**Depends on:** S1, S2.

**Delivers:** the Pi page holds HDMI ports (each port, its Display, its Frame's link and chip, the
interruption, Identify on a free port, the way to connect it), Software (version, host software,
photo app), Connection (in words; boot, identifiers, enrollment under Details) and the Danger zone
(Disconnect every Frame or Retire), in owner words with one name; `#/players/<id>` is not a route;
`PlayerPage.jsx` and its CSS are gone; the Needs-attention leftovers are gone.

**Owned files**

- `central/console/src/pages/pi-page.tsx`, `central/console/src/pages/home-page.tsx` (`pis` by `playerName`)
- `central/console/src/domain/hdmi-port.tsx`, `central/console/src/domain/hdmi-port.stories.tsx` (S3's part)
- new `central/console/src/domain/pi-equipment.tsx`, new `central/console/src/domain/pi-equipment.stories.tsx`
- new `central/console/src/domain/pi-software.tsx`, new `central/console/src/domain/pi-software.stories.tsx`
- `central/console/src/domain/equipment.ts` (`PiWrites`, `SequenceResult`)
- `central/console/src/domain/pi-header.tsx`, `central/console/src/domain/pi-header.stories.tsx`
- `central/console/src/domain/pi-link.tsx`, `central/console/src/domain/bus-link.ts`, `central/console/src/facts.js` (`busLinkState`)
- `central/console/src/domain/host-health.tsx` (`HostSoftware`)
- `central/console/src/domain/frame-picture.stories.tsx`, `central/console/src/domain/frame-position.stories.tsx` (`piHref` fixtures only; baselines unchanged)
- `central/console/src/equipmentApi.js` (`equipmentWrites` grows `unbindAll`, `retire`; `SEQUENCE_LABELS`, `RETIRE_MESSAGES` words)
- `central/console/src/ConfirmAction.jsx`
- delete `central/console/src/PlayerPage.jsx`
- `central/console/src/fleetRoutes.jsx` (`PiRoute`, `ownsHeading`), `central/console/src/routes.js`, `central/console/src/routeSamples.json`
- `central/console/src/players.js` (`piHref`, `playerName`), `central/console/src/health.js` (`playerStanding` words), `central/console/src/BindingFacet.jsx` (`piHref`), `central/console/src/pages/frame-page.tsx` (`piHref`), `central/console/src/UpdateWallPage.jsx` (`piHref`)
- `central/console/src/useSnapshot.js`, `central/console/src/hostHealth.js`, `central/console/src/wallState.js`
- `central/console/src/index.css`
- `tests/test_console_routes_r4.py`, `tests/test_console_host_health.py`, `tests/test_console_v2_posture.py`, `tests/test_console_players.py`, `tests/test_console_equipment.py` (the scan widened to `src/`), `tests/test_console_css_orphans.py` (only if its own fixture needs it)
- `tests/test_node_operator_browser.py` (its printed URL)
- `tests/browser/console_tasks.py` (`open_pi`, `player_name`, `axe_violations`), `tests/browser/test_console_catalog_browser.py` (uses `axe_violations`), `tests/browser/test_player_page_browser.py`, `tests/browser/test_operator_binding_browser.py` (Pi-side cases ~132–208, ~242–280, ~428–530, ~662–1022), `tests/browser/test_hardware_browser.py`, `tests/browser/test_host_health_browser.py`, `tests/browser/test_console_session_browser.py` (~255–280), `tests/browser/test_silent_player_browser.py`, `tests/browser/test_operator_health_browser.py`, `tests/browser/test_console_frame_page_browser.py`, `tests/browser/test_console_shell_browser.py`, `tests/browser/test_console_shell_review_browser.py` (~110–140), `tests/browser/test_output_interruption_browser.py`, `tests/browser/test_readiness_diagnostics_browser.py`, `tests/browser/test_room_lights_drawn_browser.py` (if its names need it), Home's browser tests that name a Pi with no serial (if any), `tests/browser/capture_pr45_evidence.py`, `tests/browser/capture_app_operations_evidence.py`, new `tests/browser/test_pi_page_browser.py`
- `tests/browser/catalog-baselines/domain-piheader--*.png` (delete `on-software`, `on-hardware`; `with-serial` re-rendered; add the new), `tests/browser/catalog-baselines/domain-hdmiport--*.png`, `tests/browser/catalog-baselines/domain-piequipment--*.png`, `tests/browser/catalog-baselines/domain-pisoftware--*.png` (new)

**Frozen interface**

```ts
// domain/equipment.ts — additions
export type SequenceOutcome = EquipmentOutcome | "not-attempted";
export interface SequenceResult { frameId: string; outcome: SequenceOutcome; label: string }
/** Everything the Pi page writes to the Pi's equipment. */
export interface PiWrites extends Pick<PortWrites, "identify"> {
  /** One fenced unbind per target, in order; an unknown outcome stops the rest (equipmentApi.js `unbindSequence`). */
  unbindAll(targets: readonly { frameId: string; generation: number }[]): Promise<readonly SequenceResult[]>;
  retire(playerId: string): Promise<EquipmentAnswer>;
}
// equipmentApi.js: equipmentWrites = Object.freeze({ bind, unbind, identify: identifyOutput, unbindAll: unbindSequence, retire: retirePlayer })
// SEQUENCE_LABELS.done = "disconnected"; RETIRE_MESSAGES.player_bound = "This Pi still feeds a Frame. Disconnect every Frame first.",
// unknown_player = "This Pi is no longer known to Central."
```

```ts
// domain/hdmi-port.tsx — S3's part
import type { Fact } from "../facts.js";

export type PortState = "bound" | "free" | "no-display" | "retired";

export interface PortView {
  outputId: string;
  /** "HDMI 1" */
  port: string;
  state: PortState;
  /** The Display at the photo app's last start, in words: "Display connected, 2560 × 1440",
   *  "No display connected", "Not reported". */
  display: string;
  /** Central's record of that Display at enrollment, with its age: under the row's Details. */
  enrolled: Fact;
  /** href: the Frame page's Overview (§2 D22). */
  frame: { id: string; name: string; href: string; chip: FrameChip | null } | null;
  /** On the row: `portInterrupted(<time>)`; under its Details: health.js `interruptionFor`'s fact. */
  interruption: { sentence: string; evidence: Fact } | null;
  /** players.js `identifyOffer`: a fed port is absent (§2 D24). */
  identify: { offer: true } | { offer: false; reason: string } | { absent: true };
}
/** One view per port the photo app reported for this Pi, in port order (health.js `outputStates`). */
export function portViews(snapshot: object | null, bootFacts: object | null, playerId: string): PortView[];
/** "The photo app lost this HDMI port at <time>; its Scenes carry on." */
export function portInterrupted(time: string): string;
/** A free port's way to a binding (DL P1): "Connect it from a Frame's Hardware tab", linked to `#/wall`. */
export const CONNECT_FROM_A_FRAME = "Connect it from a Frame's Hardware tab";

export interface PortRowProps {
  view: PortView;
  /** An Identify of this page is on its way: the row's button waits. */
  busy: boolean;
  /** This row's Identify answer, if the last one was for its port. */
  identified: Identified | null;
  onIdentify(): void;
}
/** One HDMI port as a group named by its port ("HDMI 1"): its Display, its Frame (link and chip) or
 *  "No Frame yet" with CONNECT_FROM_A_FRAME (a LinkToOwner to the Wall), the interruption sentence,
 *  Identify where offered (its reason as the button's description), and Details (enrolled, the
 *  interruption's evidence). It changes no binding. Buttons wrap; nothing scrolls sideways at 390 px. */
export function PortRow(props: PortRowProps): React.JSX.Element;
```

```ts
// domain/pi-equipment.tsx
/** The danger zone's opener and the confirm: "Retire Pi…", "Retire Pi 3f2a9c". */
export const RETIRE = "Retire Pi…";
export function retireAction(pi: string): string;
export interface RetireDialogProps {
  pi: string;
  /** What the person types (health.js `playerHandle`). */
  handle: string;
  playerId: string;
  /** Its ports in words, which leave the set a Frame can be connected to. */
  ports: readonly string[];
  writes: Pick<PiWrites, "retire">;
  refresh: () => Promise<unknown>;
  onClose: (taken: boolean) => void;
  /** After a taken Retire: the page heading (the Retire button is gone). */
  finalFocus: () => HTMLElement | null;
}
/** "Retire <pi>?", a field "Type <handle> to confirm" (case-insensitive), confirm `retireAction(pi)`
 *  (danger, `ready` when typed); "No undo, even after re-imaging: its id comes from its serial. To
 *  replace a Pi, disconnect its Frames instead."; outcomes by `dialogOutcome`. */
export function RetireDialog(props: RetireDialogProps): React.JSX.Element;

/** The danger zone's opener: "Disconnect every Frame…"; its confirm: "Disconnect 1 Frame",
 *  "Disconnect 2 Frames". */
export const DISCONNECT_ALL = "Disconnect every Frame…";
export function disconnectAllAction(count: number): string;
/** Under DISCONNECT_ALL while the Pi feeds a Frame. */
export const RETIRE_LATER = "Retire is offered once this Pi feeds no Frame.";
export interface DisconnectAllRequest {
  pi: string;
  playerId: string;
  targets: readonly { frameId: string; name: string; generation: number; port: string; scenes: readonly string[] }[];
}
/** Captured when the dialog opens: each bound port's Frame with its generation and live Scenes. */
export function disconnectAllRequest(snapshot: object | null, bootFacts: object | null, playerId: string): DisconnectAllRequest;
export interface DisconnectAllDialogProps {
  request: DisconnectAllRequest;
  writes: Pick<PiWrites, "unbindAll">;
  refresh: () => Promise<unknown>;
  onClose: () => void;
  /** At Close: the Retire button when the page now offers it, else the DISCONNECT_ALL button. */
  finalFocus: () => HTMLElement | null;
}
/** "Disconnect every Frame from <pi>?", lists each Frame (port, live Scenes), confirm
 *  `disconnectAllAction(n)` (danger); always ends: `{ ended: "K of N disconnected", each: { label:
 *  "Result for each Frame", lines: ["<name>: <label>", …] } }`. A conflict is never resent; an
 *  unknown stops the rest. */
export function DisconnectAllDialog(props: DisconnectAllDialogProps): React.JSX.Element;
```

```ts
// domain/pi-header.tsx — final
export interface PiHeaderProps {
  row: PlayerRow;
  headingRef?: React.Ref<HTMLHeadingElement>;
  verdict: Verdict | null;
  actions?: React.ReactNode;
  /** "Feeds:" links. */
  children?: React.ReactNode;
}                                 // `on` is removed, with its link to "the other page";
export function PiHeader(props: PiHeaderProps): React.JSX.Element;
// EntityHeader level={1}; Standing (row.standingLabel) only: the serial moves to PiIdentifiers.
```

```ts
// domain/pi-software.tsx (new)
import type { PlayerVersionView, ReleasesView } from "../generated/contract.ts";

/** This Pi's row of the Releases read, by Registry Player id; null when not listed or not read. */
export function piVersion(read: ReleasesView | null, playerId: string): PlayerVersionView | null;
/** "Version: boots 1.4.2 from its next boot (chosen for this Pi)" | "(the newest ready release)",
 *  "Version: no release is ready for it to boot", "Version: not read (<why>)". */
export function versionLine(view: PlayerVersionView | null, unread: string | null): string;
export interface PiSoftwareProps {
  version: PlayerVersionView | null;
  /** Why the Releases read is not there, or null. */
  unread: string | null;
  node: NodeDevice;
  snapshot: object | null;
  playerId: string;
  hosts: HostsRead | null;
  deviceId: string;
}
/** The Software section's body: `versionLine`, "Photo app: last heard <age>" (nodeRead.js
 *  `layerEvidence`'s "app" row), Details (HostSoftware; the photo app's facts and epoch), then the
 *  LinkToOwner "Install another version on Releases" → `#/releases`. */
export function PiSoftware(props: PiSoftwareProps): React.JSX.Element;
```

```ts
// domain/host-health.tsx — changes
/** The host's "Software" group (boot preparation, base units, base, kernel, Central's offer…). */
export function HostSoftware(props: { hosts: HostsRead; deviceId: string }): React.JSX.Element;
// HostHealthPanel: GROUPS loses "Software".
```

```ts
// domain/bus-link.ts — addition; facts.js `busLinkState` is the one judgement `busLinkFact` renders
/** A Pi's connection to Central in words, with its evidence for Details: "Connected to Central for
 *  3 min", "Not connected to Central for 3 min", "Can't tell whether it is connected to Central". */
export function piConnection(hosts: HostsRead | null, deviceId: string): { sentence: string; evidence: Fact };
```

```js
// facts.js — addition
/** @returns {{linked: boolean, age: string}|{unknown: string}} the judgement `busLinkFact` words */
export function busLinkState(busLink, readAt) {}
```

```ts
// domain/pi-link.tsx — PiLink becomes PiConnection; additions
/** The Connection section's body: `piConnection`'s sentence, "Read from Central at 21:04", then
 *  Details: the evidence, the host session (layerEvidence "host" row), PiBoot, PiIdentifiers.
 *  Retired: "Not read: this Pi is retired". */
export function PiConnection(props: PiLinkProps): React.JSX.Element;
/** The start of the box's host line now and the latest node boot offer (moved from PlayerPage's
 *  Boot section, same facts). */
export function PiBoot(props: { node: NodeDevice }): React.JSX.Element;
/** Serial (a claim), device id, Registry Player id and authority epoch, and Enrollment
 *  (players.js `enrolledFact`). */
export function PiIdentifiers(props: { row: PlayerRow; snapshot: object | null }): React.JSX.Element;
```

```ts
// pages/pi-page.tsx — final props
export interface PiPageProps {
  deviceId: string;
  snapshot: object | null;
  bootFacts: { unavailable?: boolean; loaded?: boolean; devices?: Map<string, object> } | null;
  hosts: HostsRead | null;
  refresh: () => Promise<unknown>;
  askReboot: AskReboot;
  writes: PiWrites;
  /** The Releases read (`useReleaseRead`), handed in by `PiRoute`. */
  releases: { read: ReleasesView | null; unread: string | null };
}
```

```js
// players.js
/** A box's name: "Pi <last six of its serial>", or "Pi <device id>" without one (§2 D18). */
export function playerName(deviceId, serial) {}
/** The Pi page's address (`#/hardware/<device-id>`) of a Registry Player, or null when the snapshot does not list it. */
export function piHref(snapshot, playerId) {}
// health.js playerStanding labels: "Retired <age> ago" | "Retired"; "Feeds no Frame · enrolled <age> ago" |
// "Feeds no Frame"; "Feeds <n> Frame(s)" + " · <port> free" for each free port (one free: "HDMI 2 free";
// more: "2 HDMI ports free"). players.js seen-at-boot: "Seen at boot, not enrolled".
// routes.js: Section loses "players"; `#/players…` parses to null (not a route).
// fleetRoutes.jsx: the hardware entry takes `ownsHeading: (route) => route.id !== undefined` and
// renders `PiRoute` (a host component: `useReleaseRead()`, then <PiPage … writes={equipmentWrites}
// releases={…}/>); it composes, it computes nothing.
```

```js
// useSnapshot.js
/** @typedef {{status: HealthState, reason: string|null}} CentralHealth */
export function readHealth(httpOk, body) {}   // returns { status, reason } only
// hostHealth.js: `incidentSeverity` deleted.
```

```python
# tests/browser/console_tasks.py
def axe_violations(page, selector: str = "main") -> list[dict]:
    """Inject the console's pinned axe-core (central/console/node_modules/axe-core/axe.min.js) and
    return its violations under `selector`, with the catalog walker's options."""
```

Page composition (top to bottom, as §1.1): `PiHeader` (`verdict`; Standing; boot-facts note;
"Feeds:" `OwnerLinks` to each Frame's Overview; S1's actions), `PiProgress`, Section "HDMI ports"
(`PortRow` per `portViews`, or the §1.2 empty words; one `useIdentify`), "Health"
(`HostHealthPanel`), "Light" (`PiLight`), "Software" (`PiSoftware`), "Reboots" (`RebootHistory`),
"Connection" (`PiConnection`), "Danger zone" (feeds ≥ 1 Frame: `DISCONNECT_ALL` and `RETIRE_LATER`;
feeds none and enrolled: `RETIRE`). The page's done lines (Disconnected, Retired) use
`useSaveNote`'s `say`. `fleetRoutes` passes `refresh`, `askReboot`, `equipmentWrites` and the
Releases read.

**Acceptance criteria → mutation probe**

1. `#/players/<id>` is not a route (as `#/players` already is); `PlayerPage.jsx` does not exist. — *Probe:* restore the `players` section in `routes.js`; `test_console_routes_r4.py`'s invalid-hash case for `#/players/<id>` fails.
2. The Pi page lists each port with its Display, its Frame's link and status chip, and its interruption sentence on that port alone, the evidence under its Details. — *Probe:* attach the interruption to every bound port; `test_output_interruption_browser.py` (HDMI-A-2 has none) fails.
3. The Pi page changes no binding: no port row has a Connect or Disconnect control; a free port links to the Wall with `CONNECT_FROM_A_FRAME`. — *Probe:* add a Disconnect button to `PortRow`; `test_pi_page_browser.py`'s "no binding control outside the Danger zone" check fails.
4. Disconnect every Frame lists each Frame and its live Scenes, confirms "Disconnect 2 Frames", ends in "K of N disconnected" with each Frame's result, never resends a conflict and stops at an unknown; at Close focus lands on Retire. — *Probe:* resend on `changed` in the sequence; `test_unbind_all_reports_each_frame_and_never_resends_a_conflict` (rewritten) fails.
5. Retire is offered only when the Pi feeds no Frame (a fed Pi shows `RETIRE_LATER`), is enabled only once the handle is typed, confirms "Retire Pi <handle>", and after it is taken focus is on the heading; a poll 401 under the open Retire dialog signs in and keeps the dialog with what was typed and focus in its field. — *Probe:* set `ready` always true; `test_retire_is_enabled_only_by_typing_the_handle` fails. (If the 401 case fails because Base UI's focus trap fights the native sign-in dialog, the fix is in `ui/dialog.tsx`: an erratum, not a local patch.)
6. Identify from a free port sends that port and words the answer with `identifyRequested`; a no-display port shows Identify disabled with its reason; a fed port has none. — *Probe:* drop `aria-describedby`; `test_a_bound_players_free_second_output_can_be_identified_from_both_homes` fails.
7. Every link to a Pi page is `#/hardware/<device-id>` (`piHref`). — *Probe:* return the old address from `piHref`; the href cases in `test_console_frame_page_browser.py`, `test_operator_health_browser.py`, `test_hardware_browser.py` fail.
8. The page is catalog-only: `LEGACY_MARKUP == set()`. — *Probe:* import `ConfirmAction.jsx` in `pi-page.tsx`; the legacy-markup test fails.
9. Nothing scrolls sideways at 390 px on the Pi page, and with each dialog open its confirm and Cancel/Close are inside the 390 × 844 viewport. — *Probe:* give `PortRow`'s actions `flex-nowrap`; `test_the_fleet_pages_never_scroll_sideways_at_390_px` fails.
10. `readHealth` returns `{ status, reason }` only; `incidentSeverity` does not exist. — *Probe:* restore `scheduler`; the `readHealth` shape case (new, in `test_console_host_health.py`) fails.
11. No orphan CSS. — *Probe:* keep `.roster__bind`; `test_console_css_orphans.py` fails.
12. Every action of §1.4 that lives on the Pi page is offered there once: one journey covers Identify, Restart app, Reboot's confirm, Save sensor and Remove sensor, Disconnect every Frame, then Retire's confirm. — *Probe:* hide the Danger zone for an unbound Pi; `test_pi_page_browser.py`'s journey fails.
13. One name: the heading (an `h1`), the Reboot dialog's title and the progress title read "Pi <handle>" for the same Pi on Home and on the Pi page. — *Probe:* pass `row.deviceId` as `pi` from the Pi page; `test_pi_page_browser.py`'s name check fails.
14. Words: the page's visible text outside Details and outside the Health and Light regions holds none of DL §7's bare words (Node API, NATS, bus, hub, lease, epoch, effect gate, boot offer, qualification, Host Management, App Lifecycle, Display Host, Actuator, Activation, AssetSource, Panel, Binding, Installation, calibration, draft, on screen, Refresh, Submit), with each dialog open too. — *Probe:* label the connection line "Node API link"; the scan in `test_pi_page_browser.py` fails.
15. axe finds no violation on `#/hardware/<id>` for a bound, an unbound, a seen-at-boot and a retired Pi, and with each dialog open; two ports' Identify buttons have distinct names. — *Probe:* drop the `HDMI 1` group label from `PortRow`; the axe run or the name check fails.
16. Software is one section: the version line from Releases, the photo app, and the host's software facts under its Details; Health has no "Software" group. — *Probe:* keep "Software" in `GROUPS`; `test_host_health_browser.py`'s Health-groups case fails.
17. Identify's words have one home in all of `src/`: no file but `hdmi-port.tsx` writes "Identify display", "Identify Panel" or "expires in 15 seconds". — *Probe:* write the sentence in `pi-page.tsx`; `test_console_equipment.py`'s widened scan fails.

**Tests that change**

- `tests/test_console_routes_r4.py`: `#/players/<id>` joins `INVALID_HASHES` (beside the `#/players` and `#/players?pi=x` already there) and the valid-route cases that parse it (~722, ~734) go; `routeSamples` loses players; `PlayerPage.jsx` lines go (~617, ~1031–1038 rewritten as "one Pi page owns Reboot, Retire, Restart app, Health, HDMI ports"); `LEGACY_MARKUP = set()`; comment ~106; `test_readiness_guidance_is_shared_without_reaching_display_controls[fleet]` expects `{"readinessRecovery.js"}` only (the fleet table reaches it through `updateWall.js`; `ReadinessNotice.jsx` no longer, by D5), as the neutral table does.
- `tests/test_console_host_health.py` (~17, ~119–122): `incidentSeverity` cases go; a `readHealth` shape case is added.
- `tests/test_console_v2_posture.py` (~105): the probe fixture file becomes `pages/pi-page.tsx`.
- `tests/test_console_players.py` (~217, ~228): the new names and standing words.
- `tests/test_console_equipment.py`: the scans of criteria 17 and S2's 10 widen to all of `src/`.
- `tests/browser/console_tasks.py`: `open_player` and `"players"` go; `open_pi` is the one way in; `player_name` answers "Pi <handle>"; `axe_violations` added; `tests/browser/test_console_catalog_browser.py` calls it.
- `tests/browser/test_player_page_browser.py`: Software-page cases (~101–311) fold into the Pi page (the photo app under Software; Boot under Connection › Details); `#/players/<id>` is asserted as a dead bookmark (~301, ~317).
- `tests/browser/test_operator_binding_browser.py` Pi side: ~132–208 (Identify on the Pi page's free port, new words and names), ~242–280 (Retire on the Base UI dialog), ~428–530, ~662–1022 (names "Pi …", heading level 1, Disconnect every Frame); the four Pi-side bind tests of §3 are deleted.
- `tests/browser/test_hardware_browser.py`: the Pi header's link to the other page goes (~126–128); Retire (~138–150) on the Base UI dialog with "Retire Pi <handle>".
- `tests/browser/test_host_health_browser.py`: the Software group's assertions (~240–260, ~340–350, ~398) move to the "Software" region's Details; section order `["HDMI ports", "Health"]` (~390); "Link and sessions" → "Connection" (~411).
- `tests/browser/test_console_session_browser.py` (~255–280): heading level 1; Retire on the Base UI dialog ("Retire Pi…", "Retire Pi <handle>").
- `tests/browser/test_output_interruption_browser.py` (~67–74), `test_readiness_diagnostics_browser.py` (~107–112: the Pi-page readiness assertion is deleted, D5), `test_silent_player_browser.py` (~8, ~27, ~47), `test_operator_health_browser.py` (~160), `test_console_frame_page_browser.py` (~380, ~408), `test_console_shell_browser.py` (~95), `test_console_shell_review_browser.py` (~110–140: Retire on the Base UI dialog).
- `tests/browser/capture_pr45_evidence.py`, `capture_app_operations_evidence.py`: `open_pi`.
- `tests/test_node_operator_browser.py` (~77): the printed URL is `#/hardware/<id>`.
- `tests/browser/test_pi_page_browser.py` (new): criterion 12's journey; criteria 3, 9 (dialogs in the viewport), 13, 14, 15.
- **Catalog:** `Domain/PiHeader` loses `OnSoftware` and `OnHardware` (4 baselines deleted), gains `Bound` (with `verdict` and actions), `Retired`; `WithSerial` re-rendered (2 changed); new `Domain/HdmiPort` (`PortRow`) `Fed`, `Free`, `NoDisplay`, `Interrupted`, `Identifying`; new `Domain/PiEquipment` `Retire`, `RetireTyped`, `DisconnectAll`, `DisconnectAllEnded`; new `Domain/PiSoftware` `Chosen`, `NotRead`.

### S4. Docs

**Depends on:** S3 (written from this page; lands after S3).

**Owned files:**

- `AGENTS.md`: the `central/console/src/` route-tables row and its entry points (one Pi page, `pages/pi-page.tsx`; drop `PlayerPage.jsx`).
- `docs/runbook.md`: the route table row (~341); "The Hardware list and the Hardware pages" and "The Software and screens page" become one "A Pi's page" section with §1.1's sections and §1.4's actions.
- `docs/design-language.md`:
  - §3 T3: "tabs only when the object has more than one concern; a Pi's page has none"; the phone line: "header actions wrap; they never move to a menu" (D2); the offline state: "no offline rule: Central's refusal of a request is worded" (D11); the danger zone is a `Section` titled "Danger zone" (no `tone`, D15).
  - §4 rows: `EntityHeader` (as built: `level`, `status`, `actions`; no live slot or inline title yet), `Section` (the planned `tone` removed), `Button` (the planned `size` removed: every Button is 44 px below md), `Dialog` (`finalFocus`, the popup bounded to the viewport), `SaveDialog` (`Ended`, `ready`, `finalFocus`; the `ConfirmDangerous` row says `SaveDialog danger` with `ready` does its job), `HistoryList` (Restore optional), `PiProgress` (on Home and the Pi page; "Showing again" or "Started again").
  - §4 a new member table for `PortRow`, `DisconnectDialog`, `RetireDialog`, `DisconnectAllDialog`, `RebootHistory`, `PiSoftware`, each with its story.
  - §8 rows: C4 (as built: the Pi page lists its HDMI ports read-only and links a free port to the Wall; Disconnect is a plain confirm, D20, with its reason), G3 (Restart app is built on the Pi page, for a Pi that feeds a Frame), G10 (as built), B2 (Identify: the request's sentence is the whole feedback, since Central serves no acknowledgement from the Pi, D25).
- `docs/operator-console-design.md` §9 Pis (as built: what is built and what is not: rename, logs).
- `README.md` (~65): "each box has one page" in place of "a Hardware page and a Software and screens page", and binding from the Frame's Hardware tab only.
- `.claude/skills/display-control/SKILL.md` (~454): "the Pi's page › **Reboot the Pi**".

Historical gate records (`operator-console-ddd.md`, `operator-console-ux-design.md`,
`operator-console-ux-pass2-*.md`, `production-readiness-v0.13.md`) are not edited.

**Acceptance:** `python3 scripts/check_docs.py` passes;
`grep -rnE '#/players|PlayerPage\.jsx|Software and screens|hardware-pi-page\.tsx|Reboot Player' README.md AGENTS.md docs/runbook.md docs/design-language.md docs/operator-console-design.md .claude/skills central/console/src --include='*.md' --include='*.stories.tsx'`
finds nothing; DL §4 has a row for each of the six new members and the changed rows above (a grep
for each member name in `docs/design-language.md` finds it). *Probe:* leave the runbook's route
row; the grep finds it.

---

## 6. Order, concurrency and outputs

| Slice | Depends on | Runs with | Where |
|---|---|---|---|
| S1 | — | S2 | its own worktree; its own `dist/`, `storybook-static/` |
| S2 | — | S1 | its own worktree; same |
| S3 | S1, S2 | — | one worktree on the branch tip after both land |
| S4 | S3 | — | any checkout; no build outputs |

S1 and S2 never share a checkout (§4): each slice's typecheck, lint, Python tests, browser tests and
catalog baselines run against a tree that holds only its own changes on the branch tip. The land
step is serialised (S1 first when both are ready); the second to land rebases and re-runs its
checks. Each slice commits only its own baselines. After all land, `git status --porcelain` is
empty in each worktree.

---

## 7. Test architecture

| Module | Isolation |
|---|---|
| `domain/reboot.ts`, `domain/equipment.ts` | pure; run under Node by `tests/test_console_reboot.py`, `tests/test_console_equipment.py` (no React, no DOM) |
| `fleetCommands.js` `askReboot`, `updateWall.js` `keepRow` | under Node with a stub `node.latest()` / read and a stubbed `apiWrite` (as `test_console_fleet_commands.py` does) |
| `domain/hdmi-port.tsx`, `domain/pi-equipment.tsx`, `domain/pi-software.tsx`, `domain/pi-actions.tsx` `RebootHistory`, `PiHeader`, `EntityHeader` | catalog stories with fake `PortWrites`/`PiWrites` and fixture reads (render, axe, baseline); behaviour through the browser tests on the real app |
| `patterns/save-dialog.tsx`, `ui/dialog.tsx` | catalog stories (`Ended`, `Typed`) and every browser case that confirms |
| `pages/pi-page.tsx` | browser tests on the production build against the loopback harness and the test database, with an axe run of the page and its dialogs (`axe_violations`) |

Conformance boundaries: the write port (`PortWrites`/`PiWrites`) has one implementation
(`equipmentWrites`); the reboot send path is held by the source-scan test (one POST site, one
outside caller); "back" has one judge (`rebootBackAt`) held by Node tests on both callers' inputs.
Each browser test asserts behaviour (what a person sees, what Central received), never markup
classes.

---

## 8. Maintenance risks and costs

- **Focus after a closing dialog.** `finalFocus` is called at close; if the post-write snapshot has
  not rendered yet, focus can land on a node about to vanish. Held by the focus assertions in S2 and
  S3 (Disconnect, Disconnect every Frame, Retire).
- **Base UI dialog under the native sign-in dialog.** No test has yet put the sign-in overlay over a
  `SaveDialog`; S3's Retire 401 case is the first. A failure is a `ui/dialog.tsx` erratum.
- **Home's wording drifts.** Home and the Pi page share `ACTION_WORDS`, `REBOOT_WORDS`, `playerName`
  and the reboot dialog, so a copy change in one shows in both: intended.
- **`BindingFacet.jsx` keeps legacy markup** until the Frame page's Hardware tab migrates: "one home"
  covers bind's rules and words, not its markup.
- **Update the wall's words** now come from `REBOOT_WORDS`; the frozen words keep the prefixes its
  tests assert, so the Releases page does not change visibly.
- **The node device read has no generated type**: `RebootRecord` is hand-declared, as today.
- **Cost of D6 (no Pi-side Connect).** Connecting a new Pi's port now always starts from a Frame
  (Wall › the Frame › Hardware), one more page than the Software page's chooser; DL G4's planned
  "Which Frame did you plug this into?" (from the Pis list) is untouched and stays the place a
  Pi-first bind would be designed. Open question 3 lets the owner reverse it.
- **The Pi page polls Releases** (`useReleaseRead`, the Releases page's cadence) while it is open:
  one more light GET per cadence.
- **Reused words in Health and Light** keep DL §7 words ("Host Management") outside Details (§1.5's
  finding); the word scan skips those regions until a console-wide copy pass.
- **`playerName` and the standing words change across the fleet pages** (the Hardware list too):
  intended, one name and one set of standing words everywhere; tests that hard-code "Player …" move
  in S3.

---

## 9. Screenshots for the PR (dark and light each; desktop 1280 px and phone 390 px)

Before (on `origin/main`):
1. `#/hardware/<id>`: a bound Pi (Hardware Pi page), desktop and phone.
2. `#/players/<id>`: the same Pi's Software and screens page, desktop and phone.
3. The old Reboot dialog and its history.
4. Frame page › Hardware: unbound (chooser with Identify) and bound (the Disconnect dialog).

After:
5. The Pi page, a bound Pi with two ports (one fed, one free), desktop and phone.
6. The Pi page, an unbound Pi (Retire in the danger zone), desktop and phone.
7. A reboot in progress under the header; Restart app failed ("Not restarted", Retry).
8. A free port's row with Identify's answer and the link to the Wall.
9. The Frame page's Disconnect dialog; Disconnect every Frame ended with "K of N disconnected".
10. Retire dialog with the handle half typed (confirm disabled), desktop and phone.
11. Software with its Details open; Reboots; Connection › Details open.
12. Frame page › Hardware after S2: Identify's answer and the "Set its position" call.
13. A seen-at-boot Pi (no HDMI ports yet) and a retired Pi.

Posted as one PR comment, images on the `pr-screenshots` branch, before the PR is marked ready.

---

## 10. Open questions for the owner

1. **Install on the Pi page?** (general guidance) Today Install is on Releases, one row per Pi
   (your answer of 2026-10-16). Neither Pi page offers it. Default here: the Pi page's Software
   section shows the version it boots next (read from Releases) and links to Releases. The
   alternative puts Install on the Pi page too, which changes the Releases page (outside this
   delivery).
2. **Drop the reboot's one-word reason?** (general guidance) The old Reboot section had an optional
   "Reason (optional, one word)" field; Home's reboot dialog has none, and sign-in now records who
   asked. Default here: drop it, so one dialog serves both pages. The alternative adds the field to
   the shared dialog, which changes Home.
3. **Connect a Pi's port from the Pi's page?** (general guidance) Today a port can be connected to a
   Frame from two places: the Frame's Hardware tab and the Pi's Software and screens page. The
   console's design rule is one home per setting (design language P1; the settings list names the
   Frame's Hardware tab as this one's home). Default here: one home, so the Pi page shows each port
   read-only and a free port says "Connect it from a Frame's Hardware tab" with a link. The
   alternative keeps a "Connect to a Frame…" dialog on the Pi page as a second home and amends P1.

   ```
   Default (one home)                       Alternative (two homes)
   Pi page › HDMI 2                         Pi page › HDMI 2
     No Frame yet   [Identify]                No Frame yet   [Identify] [Connect to a Frame…]
     Connect it from a Frame's Hardware tab › Frame page › Hardware: the chooser (as today)
   Frame page › Hardware: the chooser
   ```

---

## 11. Review findings (adversarial review, 2026-12-09)

Twenty-seven findings, numbered in the review's order. Each is fixed in this page; none is refuted.

| # | Sev | Finding | Fixed where |
|---|---|---|---|
| 1 | P1 | S1 not green alone: `test_host_health_browser.py:390` section order; `test_hardware_browser.py:130-133` Reboot region | S1 owns both (the order ~390, the reboot half ~129–135) and lists them under "Tests that change" |
| 2 | P1 | S3 not green alone: `test_console_session_browser.py`, `test_hardware_browser.py:138-150`, `test_host_health_browser.py:411`, routes_r4 readiness `[fleet]` | S3 owns all four; the readiness case expects `{"readinessRecovery.js"}` for fleet (reached through `updateWall.js`), reason D5 |
| 3 | P1 | S2's Identify scan fails while `PlayerPage.jsx` exists; binding ~146–208 are Pi-side; `:162`, `:472` break in S2 | S2 criterion 8's scan is scoped to `BindingFacet.jsx`, `players.js`, `domain/`; S3 criterion 17 widens it to `src/` and S3 owns `test_console_equipment.py`; S2 owns the Pi-side assertions its words break (~162, ~183–190, ~469–472); S3 owns ~132–208 |
| 4 | P1 | S1 ∥ S2 in one checkout cannot each be shown green | §4 and §6: one worktree per concurrent slice, a serialised land step that rebases and re-runs the checks |
| 5 | P2 | Facts dropped with no decision row; Panel at enrollment and the interruption reduced | §2 D17 and §2.1, one row per fact; `PortView.enrolled` and `PortView.interruption.evidence` under the row's Details |
| 6 | P2 | Light's Save sensor and Remove sensor, Health's metric disclosure missing from §1.4 | §1.4 rows; S3 criterion 12's journey covers Save sensor and Remove sensor |
| 7 | P2 | "Back" judged twice; host-line start stored twice and typed wrong | `nodeRead.js` `hostEpoch` is the one home; `AskReboot` answers the frozen request's `hostEpoch`, which `PiAsk` stores; `updateWall.js` judges through `rebootBackAt`; S1 criterion 4 |
| 8 | P2 | Identify's words in two vocabularies; `EquipmentResult.message` would overwrite bind's words; `SEQUENCE_LABELS` say "unbound" | §2 D21 (per-verb table, `BIND_MESSAGES` kept); `EquipmentAnswer` is a union (done has no words); Identify's failure words reworded in `equipmentApi.js` (S2); `SEQUENCE_LABELS.done = "disconnected"` (S3); S2 criterion 11 |
| 9 | P2 | Stale links in three stories, README, the display-control skill | S1 (`entity-header.stories.tsx`), S3 (`frame-picture.stories.tsx`, `frame-position.stories.tsx`), S4 (`README.md`, the skill); S4's grep widened to README, `.claude/skills`, the stories |
| 10 | P2 | §3 and S3's catalog disagree on PiHeader baselines | §3 now deletes `OnSoftware` and `OnHardware` (four baselines) and notes `WithSerial`'s two change |
| 11 | P2 | Two places named Software on one page | §2 D23: `HostSoftware` moves Health's group into Software › Details; S3 criterion 16 |
| 12 | P2 | One ask, two Pi names | §2 D18: `playerName` ("Pi 3f2a9c") builds `PiAsk.pi` on both pages; S3 criterion 13 |
| 13 | P2 | `Bind.taken` outlives a Disconnect; the Feeds links' target tab changed silently | `Bind.forget(frameId)` on a taken Disconnect (S2 criterion 12); §2 D22 |
| 14 | P1 | Forbidden words outside Details on the page (title, Standing, interruption, "Node API link", PiApp, `REBOOT_WORDS`) | §2 D18, D19; `PortView.interruption.sentence`; `piConnection`; `PiSoftware`'s "Photo app: last heard"; `REBOOT_WORDS["not-delivered"]` says "connection"; S3 criterion 14's scan (Health and Light excepted, §1.5's finding) |
| 15 | P1 | Restart app on a Pi that feeds no Frame always ends "Not restarted" | Offered only when the Pi feeds ≥ 1 Frame (§1.4, §1.5's finding); S1 criterion 9 |
| 16 | P1 | Pi-side Connect and Disconnect make two homes for one setting (DL P1, catalogue #122, C4) | Option (a): §2 D6, D8; the Pi page's ports are read-only with a link to the Wall; S3 criterion 3; cost in §8; Open question 3 |
| 17 | P1 | Focus lost after a taken write in the Pi page's dialogs | `finalFocus` required on `RetireDialogProps` (heading) and `DisconnectAllDialogProps` (Retire, else its opener); the Connect dialog is gone (D6); §4 Focus rule; S3 criteria 4, 5 |
| 18 | P2 | Disconnect is a danger confirm outside a danger zone; DL §5 asks confirm-or-Undo | Option (b): §2 D20 (what it loses; a plain confirm "Disconnect <name>"); S4 records it in C4 |
| 19 | P2 | DL departures not recorded (T3 phone and offline lines, §4 rows, new members) | S4's DL edits and its acceptance check |
| 20 | P2 | Per-domain header layout instead of DL §4's planned `EntityHeader` props | Option (a): §2 D2; `EntityHeader` `status`, `actions` (S1); `PiHeader` and `FramePageHeader` pass them; S1 criterion 13 |
| 21 | P2 | "Sheet-like" claim false; no height limit; no "touch" size | §1.1: a centred dialog; `ui/dialog` popup bounded to the viewport (S2); S2 criterion 13, S3 criterion 9; "touch" dropped |
| 22 | P2 | "Screens" and "Disconnect all screens" against the glossary; bare confirms | Section "HDMI ports"; "Disconnect every Frame…" confirmed "Disconnect 2 Frames"; Identify's reason names a display; Disconnect confirms "Disconnect <name>"; Retire confirms "Retire Pi <handle>" |
| 23 | P2 | Software showed no version; Open question 1 rested on it | `PiSoftware` reads this Pi's row of the Releases read (`piVersion`, `versionLine`); Open question 1's background corrected |
| 24 | P2 | `RebootHistory` a new list pattern, hidden in Details | Built on `HistoryList` (Restore optional) as its own Section "Reboots"; §2 D3 |
| 25 | P2 | No axe on the composed page; identical button names; the Pi's name not the `h1` | S3 criterion 15 (`axe_violations`); `PortRow` is a group named by its port; the hardware route's `ownsHeading` and `PiHeader` `level={1}` |
| 26 | P2 | Dead ends: Connect with no Frame; Retire undiscoverable; Identify on a fed port contradictory | The Connect dialog is gone (D6); `RETIRE_LATER` under Disconnect every Frame; Identify absent on a fed port (D24), in the wireframe, `PortView` and S3 criterion 6 alike |
| 27 | P2 | Identify's feedback does not match DL B2 | Option (b): §2 D25; S4 changes B2 |
