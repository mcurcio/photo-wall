<!-- page-kind: decision -->
# 0039 — The live map: each Home tile shows what its Node presents

**Date:** 2026-12-12 · **Page kind:** decision · **Status:** designed; being built in one pull request with [roadmap 3b-ii](../roadmap.md#3b-ii-the-live-map). **Layer:** system (one new fact in the Player's own statement, Central's read of it, and an event that brings it to Home). **Builds on:** [0017](0017-node-redesign-r3.md) C4 (the Player declares its own line), [0036](0036-home-frame-status-and-wall-actions.md) (Home, its document, Skip), [0037](0037-each-layer-states-itself.md) and [0038](0038-the-node-api-and-what-each-view-shows.md) (each layer states itself; Central consumes).

**Decision owner:** the owner. His words are quoted; everything else here is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "Merged. Proceed" | owner, 2026-12-12, chat, after 3b-i slice 3 ([#166](https://github.com/mcurcio/photo-wall/pull/166)) | guidance | build 3b-ii next |
| "each layer of the node stack states its own health on its NATS API" | owner, 2026-12-10, [0037](0037-each-layer-states-itself.md) | guidance | what a Frame presents is the Player's own statement, on its own line |
| "each hardware device has its own NATS and is responsible for its own API ... Central is a mere consumer of them" | owner, 2026-12-10, [0037](0037-each-layer-states-itself.md) Q3 | guidance | Central reads the statement; it never asks for it |
| "If I am looking at Frames, then I dont need to know if the node or player is online, because I only care about whether the Frame is available" | owner, 2026-12-10, [0037](0037-each-layer-states-itself.md) N2 | guidance | the tile shows the picture or nothing, never a Node part |

The outcome, scope and acceptance are the [roadmap's](../roadmap.md#3b-ii-the-live-map): "each Home tile shows a thumbnail of what its Pi reports it is presenting, and it changes within about 2 seconds of a Skip"; F1 and setting #106; proving what the panel lights up is out of scope. Players stay [Immich-unaware](../requirements.md#central-media-boundary).

## The whole thing in one picture

```
 Node                                   Central                                      Console (browser)
 ────                                   ───────                                      ─────────────────
 Player draws a Frame's layer           worker's link records the Player line's
   │                                    `frames` value in node_states (one row per
   ▼                                    key, replaced only when it changes)
 FrameReport.presenting  ──bus──►         │ same commit: the layer presented on a
 {layer, photo, since, window, aspect}    │ Frame changed ─► NOTIFY photo_wall_home
 on the existing `frames` key             ▼                                          EventSource
                                        web process hears it ─► GET /v1/operator/  ──"home"──► reads Home now
                                          home/changes sends the event "home"                 (If-None-Match)
                                                                                                 │
                                        GET /v1/operator/home: each Frame's        ◄─────────────┘
                                          `presenting`, served while the Frame
                                          shows (frame_showing)                     tile draws
                                        GET /v1/operator/library/thumbnails/        ◄── <asset id>, Central's
                                          <asset id>: Central's own copy                 own re-encoding
```

## Decision

1. **The Player states what it presents, in the Frame report it already writes.** `FrameReport` gains `presenting` (`contracts/node_state.py` `Presenting`): of the picture its screen last acknowledged drawing for that Frame, the topmost layer that can be seen and carries a photo: the layer (`assignment_id`), its photo (`asset_id`, Photo Wall's own id), since when on the Player's show clock, the window of the photo it draws and the Frame's shape it draws it at. None while it presents no photo (black, nothing drawn). It is level state on the Player line's existing `frames` key, put only when it changes, by the loop that already puts it: no new key, line, transport, record or poll. The Player line's schema major becomes 3, and Galleria's generated copy follows.
2. **Central keeps no copy.** The link already records the newest `frames` value in `node_states`, one row per key replaced only on a change: a photo change is one row update, the write the daylight already makes on that row. No migration and no table.
3. **Home serves it only while the Frame shows.** Each Frame on Home's document gains `presenting`, the Player's statement as it stated it, only while `contracts/layers.py` `frame_showing` says the Frame shows (its Node reached, its Player Running, its port not off), so a stopped Player's last value is never presented. `FramePhoto.presented`, which ends a tile's "Sent, waiting for the Frame", comes from the same statement: one source for what is on a Frame now. Shown history stays the Planner's own record, from the Player's `presented` observation.
4. **The picture is Central's existing thumbnail.** The tile draws `GET /v1/operator/library/thumbnails/{asset_id}`, Central's own re-encoding behind the operator's sign-in. The id is a hash of the connection, the Immich asset and its revision, so the browser never gets an Immich address and the Player stays Immich-unaware. Like every operator answer it is `no-store`: a photo shown again is read again from Central's own cache.
5. **The tile changes by an event, not by the 5 s read.** The 5 s read lands a change 0 to 5 s after the Player states it (2.5 s on average), on top of the Player's own time to draw the next photo: it does not meet "within about 2 seconds". So the commit that stores a changed `presenting`, and the status step's commit that keeps a Frame's new word, notify Home's channel; the web process sends the event `home` on `GET /v1/operator/home/changes` (Server-Sent Events); the console reads Home at once with `If-None-Match`. The event carries no data (Event Notification): Home's document stays the one read.
6. **The Frame page's header shows the same picture** (setting #106). It is always shown; there is no switch.

## What it gives up, leaves uncovered and defers

- **A write per photo change per Frame:** one `node_states` row update (and the link's cursor), as the light reading already causes. No history row is added.
- **Two transports say "presented":** the observation (an event per layer, each must arrive: shown history and start grants) and the Frame report (the state now). They are two facts; moving shown history onto the bus is the Node clean-up's, deferred.
- **The 5 s read stays** for everything else on Home and the rest of the console's snapshot: only a Frame's presented photo and its word have an event. Home stays among the design language's polled reads for the facts without one.
- **One open connection per console tab.** A proxy that closes an idle stream makes the browser reconnect by itself, and the console reads Home again on every reconnect. A deploy may wait for open streams up to the server's graceful stop.
- **A photo no wanted pool selects has no picture** (the thumbnail route serves only those): the tile says "Photo not available". Hand-placed photos come from a Source's pool, so this is rare.
- **A thumbnail Central has not cached is fetched through the media worker** (up to 2 s, else 503): the tile keeps the last picture until the new one has loaded. The bench times it.
- **"Presented since" is the Player's show clock,** Central's clock as the Player carries it within its bound, the same reading as `continuing_since`. Central keeps no receive time per photo: that would be a write per change for a minute-precision label.
- **Not proven:** what the panel lights up (out of scope).
- **Not chosen:** the console on Central's hub over NATS (owner, 2026-10-16, [#106](https://github.com/mcurcio/photo-wall/pull/106): "the goal is for NATS to become *the API*"), which needs a browser account and a way to turn an operator's session into hub credentials; polling Home every second, which is a poll; a picture cut from the Player's frame-sized copy, which Central would have to scale for every tile when the library thumbnail already exists.

## Slices

| Slice | Holds |
|---|---|
| N (tracer) | The Player states `presenting`; Central serves it on Home with the changes stream; `tests/integration/test_node_bus_presenting.py` |
| K | A skipped photo is held off its Frame's next turn too (the bench saw it again 28 s after Skip 2) |
| C | The console: the picture on each tile and in the Frame page's header, read on the event; `tests/browser/test_home_live_map_browser.py` |
| D | The owning documents, the roadmap row and setting #106 |
