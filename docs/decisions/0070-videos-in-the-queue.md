<!-- page-kind: knowledge -->
# 0070 — Videos in a Node's queue

**Date:** 2027-01-01 · **Page kind:** knowledge · **Status:** built; not run on a real Pi. **Layer:** module. **Extends:** [0067](0067-a-node-plays-its-own-queue.md)'s queue, which held photos alone, and [0069](0069-media-work-anywhere.md)'s media work with a second question.

## What it is for

- Owner, 2027-01-01 (guidance): "if an external media service is provided by Central, then the node may use that to offload processing. This also implies a part of Central that doesn’t need to be monolithic, because this media conversion utility could be a completely different scalable backend."
- Owner, same day (guidance): "I want one elegant solution where the pi is self-sufficient but Central can extend their capabilities".

A Pi plays one kind of video ([0045](0045-convert-only-what-does-not-fit.md)); most phones record another. Converting takes minutes and, on a cloud machine, 350 to 500 MiB of memory. A 4 GB Pi has about 470 MiB for all its pictures, and holds its files in memory, so a conversion and a recorded video of 200 MB probably do not fit beside them. That is worked out, not measured on a Pi. So the first videos in a Node's queue are made into **clips** by the media service.

## The words

| Word | Meaning |
|---|---|
| **Clip** | One video of the library, whole and upright, without sound, as a file every Player plays. One suits every Frame |
| **Coming** | An item whose clip is not made yet. Everything else goes on without it |

## How it goes

```mermaid
sequenceDiagram
    participant P as Player
    participant C as Content (on the Pi)
    participant S as Media service
    participant I as Immich
    C->>S: POST /v1/clip: this video
    S->>I: the original
    S-->>C: an empty line every 5 seconds
    Note over C,P: photos go on
    S-->>C: the clip's digest, size and length
    C->>P: the queue, with the clip in its place
    P->>C: GET the clip
    C->>S: GET /v1/clips/<digest>
    S-->>P: its bytes, through Content
```

| Part | Knows |
|---|---|
| `media/work/clip.py` | The question and its answer (`Clips`), apart from `MediaWork`: whoever makes pictures need not make clips |
| `media/work/clip_room.py` | Making each clip once, by the recipe of Central's own copies (`media/prepare.py`), and keeping it on disk. The service's alone: an import contract keeps ffmpeg's code off the Pi |
| `appliance/content/making/clips.py` | The one clip this Node waits for (`ClipLine`), and when to ask again. No queue: it asks `Wanting` |
| `appliance/content/shelf.py` `Coming` | That an item waits for its clip |

## The rules

1. **Nothing waits for a clip.** An item that is coming is passed over, keeps its place, and plays once it can. Of its own picks a queue lets two wait for their clips at a time; and where its source has photos too, no more than four of its picks that wait are videos, so photos are there when the service is not.
2. **The clip stays with who made it.** The service keeps the file; the Pi remembers its digest. The bytes pass through Content to the Player, which holds them in the media cache it has for Central's videos. The Player is told of two clips ahead at most, and of the photos past them.
3. **Asking again is always right.** The same question has the same answer: a clip that is kept is answered at once, one being made is shared, one that is gone is made again. So there are no job numbers. The work stops when nobody waits for it.
4. **Silence is an answer.** The service says every 5 seconds that it is at work. After 20 seconds without a word it is taken for gone. A video that failed for now is asked for again after 1, 5, then every 15 minutes, and the next one is asked for meanwhile.
5. **A video plays whole.** Its turn is its own length, from the cross-fade that brings it to the one that takes it away. One shorter than 5 seconds plays again until it fills them. With a time of its own it stays that long: cut short, or starting again.
6. **What cannot be converted is left out.** A pick of the Node's goes, and is not picked again until the Node starts again or has another setup; the service remembers it until it starts again. After three in a row the Node waits a minute before each next. One that a person asked for stays and says why. This is said of the video alone: a full disk or a slow moment at the service is a failure for now (rule 4).

7. **An older picture is better than dark.** What is on screen stays until something of the queue that replaces it has reached the Player.

Without a media service nothing changes: a Node picks photos alone, and a video someone asks for says `needs-a-media-service`.

## Costs and limits

- **No service, no videos, yet.** This falls short of a Node that does what it can by itself, in two ways:
  - **A video already of the kind a Pi plays** needs no conversion, and the Pi could play it as recorded. Nothing found stands in the way; it is the next piece. It needs no ffmpeg, only a look at the file's own tables.
  - **Converting on the Pi** is open, not ruled out. Memory is the likely limit (above), and it is to be measured on a Pi before it is built or dropped. Whoever makes clips answers `Clips`, so the Pi's own maker can be added beside the service's.
- **HDR videos are converted by nobody** ([0045](0045-convert-only-what-does-not-fit.md)), and neither is one over 5 minutes or 256 MB. The service fetches an HDR video whole before it can tell.
- **One at a time** at a service, whoever asks. **One service behind an address:** two would not share what they keep, and a clip asked of one and fetched from the other is found missing, and asked for again a minute later. Nodes can be given different services.
- **First come, first made:** a video a person asks for waits for the one being converted, and its Frame's own order is kept.
- **Some are converted twice,** by Central's worker for its own plan and by the service, for as long as there are both.
- **Each clip crosses the network twice:** from the service to the Pi, and the original from Immich to the service.
- **The service needs a disk:** up to 1 GB of clips (a setting) and the one original it works on. In a folder that is lost when it restarts, clips are made again as they come up.
- **While the service is away** clips the Player holds still play; the others are passed over.
- **Update Central before the Nodes,** as always: a Central of before this does not know an item's length, and shows the queue as not answered while a video is in it.
