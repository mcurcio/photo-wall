<!-- page-kind: decision -->
# 0040 — Replace a Pi, and New Nodes waiting

**Date:** 2026-12-14 · **Page kind:** decision · **Status:** accepted by the owner (2026-12-14, answers below); not built. **Layer:** system (one binding write that moves a Frame, Central's readiness rule on that write, a Node's ports reassigned from its page, and the console's places for them). **Builds on:** [0030](0030-frame-box.md) (the Position is one box on the screen), [0036](0036-home-frame-status-and-wall-actions.md) (Home, its rows), [0038](0038-the-node-api-and-what-each-view-shows.md) (Hardware, a Node's page). Roadmap: [6, its first split](../roadmap.md#6-setup-and-hardware-life) (G4, B1).

**Decision owner:** the owner. His words are quoted; everything else here is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "6 and 7 before 5b"; Photo Wall is "just for my house" | owner, 2026-12-14, chat | guidance | this split comes first |
| Q1 "When the new Pi drives the same display, should the Frame keep its Position with no re-check?": "Yes" | owner, 2026-12-14, chat | decision | [decision 3](#decision) |
| Q2 "Should a whole-Pi replace keep port numbers?": "No guarantee. An operator might accidentally wire them backwards and should be able to reassign via the node configuration" | owner, 2026-12-14, chat | decision | [decisions 2 and 4](#decision) |
| Q3 a "Swapped a Pi?" row on Home, only when a Frame is dark because its Pi is offline: "Ok" | owner, 2026-12-14, chat | decision | [decision 5](#decision) |
| Q4 a free port's screen names its Node, passive, no button: "Ok" | owner, 2026-12-14, chat | decision | [decision 6](#decision) |
| Q5 one record, then two pull requests: "Ok" | owner, 2026-12-14, chat | decision | [slices](#slices) |
| Identify: "2. Remove" | owner, 2026-12-11, [0038](0038-the-node-api-and-what-each-view-shows.md) | decision | nothing here asks a screen to flash; decision 6 is a passive line |

## Today

A dead Pi is swapped by hand: Disconnect every Frame on the old Node's page, then on each Frame's Hardware tab choose the new Node's port and connect it ([runbook](../runbook.md#retire-replace-and-revoke)). Every bind and unbind raises the Frame's `generation`, so its Position must be committed again before the Frame is ready (`central/displays/model.py` `readiness`): a swap of a Pi that drives the same displays costs a Position check per Frame. A Node's page shows its ports read-only; a port is connected only from a Frame's Hardware tab (#122, [design language](../design-language.md) P1).

## Decision

1. **A move is one write.** `PUT /v1/operator/frames/{id}/binding` keeps its shape and meaning (bind a Frame to a Node's port, `expected_generation`); when the Frame is already bound elsewhere it now moves it in the same transaction: the old port is left, the new one taken, one `generation` step, both Nodes woken. Today it already does this; what is new is decision 3 and the places that offer it. **Replace with…** on the Frame's Hardware tab is that write, choosing among free ports with a display on other Nodes.
2. **A whole Node is replaced in one write.** `POST /v1/operator/node/devices/{old}/replace` with `{"by": new_device_id, "expected": {frame_id: generation, …}}` moves every Frame the old Node feeds onto the new Node, in one transaction, or refuses all of it. Each Frame goes to **the new Node's port that shows the Display its Position names** (the same display, recognised as 1b recognises it: by serial, or by make and model on that Frame). The owner's Q2: port numbers are not guaranteed, an operator may wire a Pi backwards. A Frame whose display is not seen on the new Node goes to the free port with a display that is left, in port order; if there is none, the write is refused naming the Frame (`replace_no_port`). A new Node that feeds a Frame already is refused (`replace_target_busy`). The old Node keeps its record and feeds no Frame; Retire is offered after, never done by itself.
3. **A move to the same display keeps the Position.** When the Display seen on the new port is the Display the Frame's Position commit names (`position_display_id`), the move carries the commit to the new `generation` in the same transaction, so the Frame stays Ready. Otherwise it reads Position needed (or Display changed) as today. This is the readiness rule's one change: "every bind needs a new Position" becomes "every bind to another display needs a new Position". The display's own picture settings already follow the display (1b); Schedules and Scenes target Frames and are untouched.
4. **A Node's ports are reassigned from its page.** The owner's Q2: "should be able to reassign via the node configuration". Each HDMI port on a Node's page gains **Feeds…**: choose one of this Node's Frames, or none. Choosing the Frame the other port feeds swaps the two in one write (`POST /v1/operator/node/devices/{id}/ports` with the whole port map and each Frame's `expected_generation`). Decision 3 applies to each Frame. This replaces "binding only on the Frame's Hardware tab" for a Node's own Frames: a Frame is still connected to a new Node from its Hardware tab, and the design language's P1 entry says so.
5. **New Nodes waiting.** Hardware's list opens with a card per Node that feeds no Frame, is online, has a display on a port, and first enrolled or came back within the last 24 hours: "Node 4b1c2d is waiting. Which Frame did you plug this into?" It lists Frames whose Node is Offline first, then free Frames. Choosing a Frame fed by an offline Node offers **Replace Node 3f2a9c with this one** (decision 2) and, for a Frame alone, the move (decision 1). Home gets one row, only when a Frame is Not showing because its Node is Offline and such a Node waits: "Swapped a Pi? Move Kitchen to Node 4b1c2d", one link to the card. The card and the row are worked out on read from facts Central has (enrollment, reach, ports), never stored.
6. **A free port's screen names its Node.** The holding slate of a port that feeds no Frame reads "Node 4b1c2d · HDMI 1 · not connected to a Frame". It is passive: nothing asks for it and nothing flashes. Two new Nodes are told apart by reading their screens. The Node knows its own name (its serial), so the line needs nothing from Central.

## What it gives up, leaves uncovered and defers

- **A Position kept across a swap trusts the display's identity.** A display with no serial is recognised by make and model on that Frame, so a swap to another unit of the same model keeps the Position too. The Frame shows its old box on the new unit, and the Position tab corrects it. The alternative was to ask for Position after every swap, which the owner declined (Q1).
- **The mode is not compared.** A same display run at another mode by the new Pi keeps a box made for the old one; the box is in proportions of the screen ([0030](0030-frame-box.md)), so it scales, and the bench checks it.
- **Matching by display first** can move a Frame to the "other" port number. That is the owner's Q2, and decision 4 undoes any wrong match.
- **No "Replace" for a Node that is still online.** Decision 2 works on any Node, but the card and the Home row only suggest it when the old Node is Offline.
- **Retire stays a separate step,** as before: a replaced Pi may come back as a spare.
- **Deferred:** several walls (6's third split), the setup checklist and network-boot self-test (6's first split, moved last by the owner on 2026-12-14).

## Slices

| Slice | Holds |
|---|---|
| A | Central: decision 3 on the binding write, the Node replace (2) and port map (4) writes with their refusals; DB tests: the Position kept on the same display and needed on another, a backwards-wired replace landing each Frame on its display, an all-or-nothing refusal |
| B | The console: Replace with… (1), Replace this Node with… (2), Feeds… (4), New Nodes waiting and the Home row (5); browser tests; runbook › Retire, replace, and revoke rewritten |
| C | The Pi: the free port's line (6), with the render bench on the test Pi |

A and B are one pull request; C is its own.
