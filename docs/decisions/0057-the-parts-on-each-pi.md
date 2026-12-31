<!-- page-kind: decision -->
# 0057 — The parts on each Pi, and what they ask of each other

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** the owner answered its three questions on 2026-12-31 ("Yes to all"). Nothing here is built. **Layer:** system (the parts and their interfaces; how each works inside comes with its step). **Full page, with the interface sketches:** [Shows on every Pi](https://claude.ai/artifact/8Kx1Zaf5MphUknDCxWKj8h), private to the owner. **Builds on:** [0044](0044-content-decides-time-and-central-claims-players.md) (the domain). **Amends:** [0006](0006-central-authority-and-stateless-players.md), [0021](0021-power-timetable-and-repeating-schedules.md), and the [Central media boundary](../requirements.md#central-media-boundary).

**Decision owner:** the owner. His words are quoted; everything else is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "Nodes should be generally self-contained — eventually with their own native web server — and Central is merely an optional aggregation and coordination tool." | owner, 2026-12-24, chat | guidance | the shape below |
| "Yes to all", to the three questions below and the recommendation on each | owner, 2026-12-31, project chat | guidance; the options were worded by the agent | [the three answers](#the-three-answers) |

R1, from [0044](0044-content-decides-time-and-central-claims-players.md#requirement), still binds: once it is running, however it was loaded, a Node shows photos with no Central on the network.

## The three answers

| Question | Current choice | Gives up |
|---|---|---|
| Where is a Pi's setup kept while the Pi is off? | With whatever boots it, or on its own drive if it has one. Central keeps it for a Pi that Central boots | A change made while that host is away is lost if the Pi then loses power |
| May a Pi fetch photos from Immich itself? | Yes, for its own shows only. Central's shows still get their photos from Central | Each Pi holds an Immich key. Cropping is plainer. Only HEVC videos that are not HDR play, and Immich makes H.264 copies unless it is set otherwise |
| Do picture settings and Night off live on the Pi? | Yes, and Central changes them there | A Pi that is off cannot be changed. A house rule is one copy per Pi, which can differ if one was away |

## The parts

```mermaid
flowchart LR
    subgraph pi [On every Pi]
        page[Web page] -->|changes| setup[Setup]
        setup -->|what to show, when| runner[Showrunner]
        setup -->|Night off| displays[Displays]
        runner -->|the stack| player[Player]
        runner -->|which photos| content[Content]
        content -->|files| player
    end
    subgraph central [Central, optional]
        console[Console]
        shows[Showrunner]
        keeper[Keeper]
    end
    console -->|changes| setup
    shows -->|claims, sends queues| runner
    player -->|what it plays| shows
    setup -->|saves| keeper
```

| Part | Owns | Never |
|---|---|---|
| **Setup** (new) | Everything set on one Pi: Scenes, Schedules, photo sources, Frames and Positions, picture settings, Night off | Holds the library key where anyone can read it back |
| **Keeper** (new) | A Pi's setup while it is off: a drive, or the host that boots the Pi | Edits it |
| **Showrunner** (on the Pi: new) | Which show is on top, Free or Claimed, and each show's queue. The same program in Central, for shows across Pis | Waits for Central |
| **Content** (on the Pi: new) | Finding and fetching photos, from Immich for the Pi's own shows and from Central for Central's | Decides where a photo shows |
| **Player** (exists) | Playing the top queue, and saying what started and ended | Chooses a picture, or knows about Immich |
| **Displays** (exists) | Whether each screen is on, by Night off or a hold | Knows what is playing |

## Design rules

1. **One showrunner, two places.** A Scene behaves the same wherever it lives.
2. **One way in.** A Pi's page and Central use the same requests, and both see every change.
3. **Nothing on the Pi waits for Central.** When Central does not answer, the Pi uses what it has and says so.

## Written rules this changes

| Rule | Becomes | When |
|---|---|---|
| [Requirements](../requirements.md#central-media-boundary): "Players … must never contact Immich directly" | "The Player never knows about Immich. A Node's Content may contact Immich, for that Node's own shows." | Written now; built in step 5 |
| [0021](0021-power-timetable-and-repeating-schedules.md): Central works out Night off and sends set times for seven days | The Pi works out its own rule | With the step that builds it |
| [0006](0006-central-authority-and-stateless-players.md): a Player keeps nothing | A Node owns its setup, and its keeper holds a copy | Step 3 |
| [0028](0028-room-light.md): no room-light word means black | Full strength, on a Pi that has had no word since it started | Step 3 |

## Costs

- **Memory is the main risk, and it is not measured.** A 4 GB Pi had 645 MiB left for photos on the board measured, and could have as little as 184 MiB on another. Step 3 measures before it builds. If the new programs do not fit, R1 needs an 8 GB Pi or a smaller design, and that goes back to the owner.
- A network-booted Pi shows its own shows for the moments between a power cut and Central's claim.
- Whether a Pi's page asks for a sign-in is open. Until it is answered there is none.
- **Not planned:** Pis coordinating with each other without Central.

## Order

1. A queue per show, and the part of the Pi's Showrunner that holds the stack. First proof: short videos over hour-long photos.
2. Pace: built ([0054](0054-pace.md)).
3. Setup, the whole Showrunner, and Displays on the Pi. Night off is built first and on its own, because it needs none of step 1.
4. Controls on the Pi's own page ([0055](0055-a-page-on-each-pi.md) is the read-only one).
5. Photos without Central, which meets R1.
