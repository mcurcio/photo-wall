<!-- page-kind: knowledge -->
# 0063 — A Pi keeps a show of its own

**Date:** 2026-12-31 · **Page kind:** knowledge · **Status:** built as described; not run on a real Pi. The owner has one open question ([the Immich key](#the-immich-key)). **Layer:** module. **Builds on:** [0044](0044-content-decides-time-and-central-claims-players.md) (the domain), [0057](0057-the-parts-on-each-pi.md) (the parts), [0058](0058-a-covered-show-rests.md) (a covered show rests).

## What it is for

R1 ([0044](0044-content-decides-time-and-central-claims-players.md#requirement), requirement): "Once it is running, however it was loaded, a Node shows photos with no Central on the network." Until now a Pi could only repeat what Central had sent it, and a Player that started with Central away stayed black.

A person picks a saved photo source for a Pi, in Central. From then on that Pi keeps the choice, finds and fetches the photos from Immich itself, and shows them on its Frames wherever Central has nothing.

## When a Frame shows it

It stands at the bottom of the Frame's stack, and [0058](0058-a-covered-show-rests.md)'s rule holds unchanged: a show plays from the instant nothing opaque above it can play, and once uncovered it plays on until something above it is drawn.

| Situation | The Frame shows |
|---|---|
| Central has something it can show there | Central's, always ("Central always wins", owner, 2026-12-29, guidance) |
| Central is away and the Player holds photos of its show ([0032](0032-the-player-continues-centrals-plan.md)) | Central's show, repeating those: the Pi stays Claimed ([0044](0044-content-decides-time-and-central-claims-players.md#a-player-is-free-or-claimed)) |
| Central planned a show, but none of its photos arrived | The Pi's own show |
| Central's show ended and nothing follows, or no Scene reaches the Frame | The Pi's own show, in place of the kept last photo or of black. "Stay black" (owner, 2026-10-10) was said of a Pi with nothing of its own to show; it still holds where no source is picked |
| The Player starts with Central away | The Pi's own show, on the Frames as Central last placed them |

## The parts

```mermaid
flowchart LR
    console[Console] --> central[Central: own show setting]
    central -->|"content.method.setup (with the key)"| content[Content, on the Pi]
    immich[(Immich)] --> content
    content -->|"bus: queues and placement"| player[Player]
    content -->|"photos, 127.0.0.1 only"| player
    player -->|"bus: what each Frame presents"| content
    content -->|"bus: which setup it holds"| central
```

| Part | Owns | Never |
|---|---|---|
| **Central**, `central/own_shows` | Which source each Pi shows of its own; sending the setup again whenever the one Content states differs | Chooses the photos |
| **Content**, `appliance/content` (new program) | The setup as last sent (the source, the Frames' placement, the Never show list, the key), the photos it holds, each Frame's queue. All in files in memory, so Content starting again loses nothing | States the key, or decides when a photo shows |
| **Player**, `player/own_show.py` and the executor | Playing each queue beneath everything of Central's | Knows about Immich |

**The placement** (which Frame is on which port, its Position, mat and light) has one owner, Central. Content holds the copy Central last sent and states it with the queues, so a Player that starts alone can be set up from it. Central's own configuration replaces it when it arrives.

## The own show stays out of Central's way

- Its state in the Player is separate from the plan's: a new enrolment does not clear it, and a picture of it on screen stays until Central's is drawn.
- It makes no observation, readiness, failure or carried entry. The Player's line marks what it presents as the Pi's own.
- Its files are pinned in the Player's cache only while they are up, so Central's downloads always have the room. One dropped is read again from Content.
- Its turns run on this Pi's own running clock. When Central's time arrives or moves, they move with it, and the picture on screen stays.

## The queue

Each Frame has one list of still photos, each with its own seconds. The Player shows them in order, skips one it does not hold or that another Frame of the Pi shows now, and starts again at the top after the last. A picture on screen is never swapped.

When the Player says a photo is up, Content looks for new ones and puts each in place of one already shown, one for one. While Immich is away nothing is replaced, so the Player goes round the ones it holds. A failed ask is tried again, waiting longer each time. A photo is in one Frame's list at a time.

Which photos: Content asks Immich for a random few that match the source, through the one Immich client (`media/immich.py`), and leaves out what the source excludes, stacked copies, partners' photos and the household's Never show list. A photo that does not fill the Frame without cutting a face is left out by the wall's own fit rule (`central/wall_plan/fit.py`), which then places it.

## The Immich key

The key goes from Central to Content in a method call, never onto a stream, because anyone on the home network may read what a Pi's bus stores ([0017](0017-node-bus.md), the read-only door). Content keeps it in a file only it can read, in memory. Central sends it only to a Pi that feeds a Frame and has an own show.

**What that leaves open:** a Pi keeps nothing while it is off, so Central knows it only by its serial. Someone on the home network who poses as such a Pi is sent the key. Which key that is, Central's own or one made for the Pis, is the owner's open question; today it is Central's own.

## Costs and limits

- **Memory.** Content is a program of its own with its own limit (160 MiB). Measured on a cloud machine, not on a Pi.
- Photos are Immich's preview copies. What stands out in a photo besides its faces is not measured on the Pi, so its placement is plainer than Central's.
- Central's photo on one Frame can start while the Pi's own list shows the same one on another. The own one leaves at its next turn, not at once.
- **R1 is met for** a Pi that has a source picked and has heard from Central since it was powered on. **Not built:** a Pi that is powered on with Central away (it has no setup: the keeper's part, [0057](0057-the-parts-on-each-pi.md)), and a source for a Pi nobody picked one for.
- **Also not built:** videos, a choice of Transition, more than one own show on a Pi, Schedules on the Pi, and freeing a Pi from Central on its page.
