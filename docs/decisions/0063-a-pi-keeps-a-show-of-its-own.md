<!-- page-kind: knowledge -->
# 0063 — A Pi keeps a show of its own

**Date:** 2026-12-31 · **Page kind:** knowledge · **Status:** built; **The queue** below is replaced by [0067](0067-a-node-plays-its-own-queue.md), the rest holds; not run on a real Pi. **Layer:** module. **Builds on:** [0044](0044-content-decides-time-and-central-claims-players.md) (the domain), [0057](0057-the-parts-on-each-pi.md) (the parts), [0058](0058-a-covered-show-rests.md) (a covered show rests).

## What it is for

R1 ([0044](0044-content-decides-time-and-central-claims-players.md#requirement), requirement): "Once it is running, however it was loaded, a Node shows photos with no Central on the network." Until now a Pi could only repeat what Central had sent it, and a Player that started with Central away stayed black.

A person picks a saved photo source for a Pi on its page in the console (Hardware › the Node › Own show), and how long each photo shows (one minute until they pick another). From then on that Pi keeps the choice, finds and fetches the photos from Immich itself, and shows them on its Frames wherever Central has nothing.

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
| **Player**, `player/queue_turns.py` and the executor | Playing each queue beneath everything of Central's | Knows about Immich |

**The placement** (which Frame is on which port, its Position, mat and light) has one owner, Central. Content holds the copy Central last sent and states it with the queues, so a Player that starts alone can be set up from it. Central's own configuration replaces it when it arrives.

## The own show stays out of Central's way

- Its state in the Player is separate from the plan's: a new enrolment does not clear it, and a picture of it on screen stays until Central's is drawn.
- It makes no observation, readiness, failure or carried entry. The Player's line marks what it presents as the Pi's own.
- Its files take only free room in the Player's cache, and go before any of Central's, spares included; they are pinned only while they are up. One dropped is read again from Content once there is room.
- Its turns run on this Pi's own running clock. When Central's time arrives or moves, they move with it, and the picture on screen stays.

## The queue

**Replaced by [0067](0067-a-node-plays-its-own-queue.md):** a queue whose items play once, in order, and that others may edit. What follows is how it was.

Each Frame has one list of still photos, each with its own seconds. The Player shows them in order, skips one it does not hold or that another Frame of the Pi shows now, and starts again at the top after the last. A picture on screen is never swapped, only ended early: when its photo is listed no more (a Never show, another source, another rule) or its turn is now shorter, it goes with the usual fade once the next one is prepared, about seven seconds later. A photo that cannot be drawn is passed over until the list is stated again.

When the Player says a photo is up, Content looks for new ones and puts each in place of one already shown, one for one. While Immich is away nothing is replaced, so the Player goes round the ones it holds. A failed ask is tried again, waiting longer each time. A photo is in one Frame's list at a time; every Frame gets its first before any gets its second, and a Frame with none is lent one of another's that holds several.

**When the source, the photo fit or the Frame's shape changes,** the old photos stay until Immich has answered: each new one takes an old one's place, and once Immich has no more to give, what is left of the old goes. A photo that suits both stays in its place, judged again.

Which photos: Content asks Immich for a random few that match the source, through the one Immich client (`media/immich.py`), and leaves out what the source excludes, stacked copies, partners' photos and the household's Never show list. A photo that does not fill the Frame without cutting a face is left out by the wall's own fit rule (`central/wall_plan/fit.py`), which then places it.

## The Immich key

The key goes from Central to Content in a method call, never onto a stream, because anyone on the home network may read what a Pi's bus stores ([0017](0017-node-redesign-r3.md), the read-only door). Content keeps it in a file only it can read, in memory. Central sends it only to a Pi that feeds a Frame and has an own show.

**What that leaves open:** a Pi keeps nothing while it is off, so Central knows it only by its serial. Someone on the home network who poses as such a Pi is sent the key.

**It is also open to any program on the Pi itself.** The Pi's bus asks nothing for a name or password on the Pi's own address, so a program running there can listen to the calls as they pass, the key among them, and could even have the bus keep them where the home network may read. Only Photo Wall's own programs run there today. Closing it means giving each program its own account on the bus, or encrypting the setup to a key Content makes; neither is built.

**Which key: the one Central already uses** (owner, 2026-12-31, guidance: picked "The key Central already uses" on a card worded by the agent, over a second key just for the Pis and a separate Immich account). It needs no setup. If a Pi's key leaks, the one key Central uses is replaced, and Central sends the new one to every Pi that has a show of its own. This changes the older rule that only the media worker holds a library's address and key ([module media](../module-media.md#responsibility-and-decomposition)).

**Which address.** Central may reach Immich by a name that only its own cluster resolves, which a Pi cannot. So the deployment may give the Pis one of their own, `PHOTO_WALL_IMMICH_NODE_URL` ([runbook](../runbook.md#the-deployments-immich)); without it they use Central's. Central keeps its own, so its downloads stay inside the cluster.

The call crosses the home network on Central's link to the Pi, which is not encrypted, as everything on that link.

## Costs and limits

- **Memory** (as it was; now [0069](0069-media-work-anywhere.md#costs-and-limits)). Content is a program of its own with its own limit, 128 MiB. Its peak was about 101 MiB on a cloud machine; it is not measured on a Pi. It decodes at most 2.5 million pixels (Immich's default preview is about 1.4 million): a larger JPEG is decoded at half its size or less, and a larger WebP or PNG is passed over. With it, a board that states just the least memory a 4 GB class may have keeps 8 MiB of room for pictures in the memory table; a real 4 GB board states more and keeps about 469 MiB (`appliance/kernel/capacity.py`).
- **Changed by [0069](0069-media-work-anywhere.md):** pictures are made from the original, and Content's limit is 224 MiB. As it was: photos are Immich's preview copies, so on a 4K Frame they are softer than Central's. Each Frame holds 12 of them. What stands out in a photo besides its faces is not measured on the Pi, so its placement is plainer than Central's.
- Every change of what the Pi is sent (the source, the Never show list, the photo fit, the house settings, a Frame's Position or connection, the library's key) is sent at once. A Pi that did not answer is tried again within a minute.
- Black that Central plays, a Black Scene for one, stands above the Pi's own show. With Central away that black lasts as long as Central's plan said, for good when it named no end.
- When Central has a show for a Frame and its photo is neither there nor on its way, the Pi's own photo is up and the console says the Frame "Needs a look".
- The fade between two photos is 1.5 s, with no setting.
- The console shows "The Node's own photo" in place of a picture of it, and offers no Never show for it: Central does not know the photo. A Never show made elsewhere is kept to.
- Home Assistant's Galleria of an older release does not know the mark on the Pi's own photo and drops that Frame's report while one is up. Update Galleria with the release.
- A Photo source a Pi shows cannot be deleted, like one a Scene uses.
- Central's photo on one Frame can start while the Pi's own list shows the same one on another. The own one leaves at its next turn, not at once.
- Content uses Central's own rules for what fits and what a source leaves out, so a few of Central's modules (from `central/photo_library`, `central/wall_plan`, `central/displays`; listed in `debian/photo-wall-node-content.install`) ship on the Pi. They are pure rules with no database. Moving them to `rules/` is a follow-up.
- **R1 is met for** a Pi that has a source picked and has heard from Central since it was powered on. **Not built:** a Pi that is powered on with Central away (it has no setup: the keeper's part, [0057](0057-the-parts-on-each-pi.md)), and a source for a Pi nobody picked one for.
- **Also not built:** videos, a choice of Transition, more than one own show on a Pi, Schedules on the Pi, and freeing a Pi from Central on its page.
