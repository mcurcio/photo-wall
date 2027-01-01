<!-- page-kind: knowledge -->
# 0067 — A Node plays its own queue

**Date:** 2027-01-01 · **Page kind:** knowledge · **Status:** the queue and its page in the console are built, for photos; not run on a real Pi. **Layer:** module. **Changes:** [0063](0063-a-pi-keeps-a-show-of-its-own.md) (its list of photos becomes a queue), and the direction of [0044](0044-content-decides-time-and-central-claims-players.md) and [0057](0057-the-parts-on-each-pi.md) (below).

## What it is for

- Owner, 2027-01-01 (guidance): "The idea that the pi plays its “own show” until central steps in implies two different paths towards playing content. I want one elegant solution where the pi is self-sufficient but Central can extend their capabilities and is well versed in the node APIs so it can interact with Players In real time."
- Owner, same day (guidance): "Central shouldn’t only program the “next” asset — it should be able to manipulate the queue of pending items".
- Owner, same day (guidance): "the node should aim to do as much natively as it can, including doing any viable photo cropping and facial detection. But if an external media service is provided by Central, then the node may use that to offload processing."
- Owner, on the design, same day (guidance): "It looks like a good starting point. Design it to be modular so we can revise and restructure later. Domain driven design".

So a Node has one way to play: **its own queue for each Frame**. The Node fills it from its Scene; anyone may ask it to change what is in it. This record is the first step. Central's timed plan still plays over the queues as before, until the queues can do all it does and it is taken out.

## The words

| Word | Meaning |
|---|---|
| **Item** | One photo, or video ([0070](0070-videos-in-the-queue.md)), in one queue, with an id for life. The same photo queued twice is two items |
| **Queue** | What waits for a Frame, in order; what is **up**; and the last few **shown** |
| **Pick** | An item the Node added by itself, from its Scene. The Node adds picks at the end while fewer than 8 items wait, and picks none of the last 48 shown; a smaller source comes round again, the longest shown first |
| **Everyday queue** | The queue a Frame shows when nobody asked for anything else |
| **Show now** | Another Scene on some Frames at once, in queues of its own, until a time or until asked to go back |
| **Asker** | Who asks: a **person**, or a **program** that acts for nobody in particular |

## The parts

```mermaid
flowchart TD
    asker["Whoever asks: Central, a page, a script"] -->|"queues, edit-queue, skip, show-now, back-to-normal"| content
    subgraph pi [On the Pi: appliance/content]
        content[content: runs them together] --> programme["programme: which queue a Frame shows"]
        content --> choosing["choosing: which photos suit a Scene and a Frame"]
        content --> making["making: the file the Player shows"]
        programme --> queue["queue: what waits, and what may be done to it"]
    end
    content -->|"each Frame's next 8, ready to show"| player["Player: when each shows"]
    player -->|"what is up"| content
```

| Part | Knows | Never |
|---|---|---|
| `appliance/content/queue` | The order, and the rules of an edit. Pure | Immich, files, Scenes, screens |
| `appliance/content/programme.py` | The everyday queue and a Show now over it. Pure | How a photo is found |
| `appliance/content/choosing` | Which of the library's photos suit, and where each is cropped | The order they show in, or how a file is made |
| `appliance/content/making` | The file the Player shows, and who is asked to make it ([0069](0069-media-work-anywhere.md)) | Why a photo was chosen |
| `appliance/content/shelf.py` | Which items have a file, and what is said of them to the Player and to askers. Pure | Immich, the disk |
| `player/queue_turns.py` | When an item shows, and the fade into it. Pure | What is in the queue, or why |
| `contracts/node_queue.py` | The two languages spoken about a queue: to the Player, and to askers | Any rule |

The import contracts in `pyproject.toml` keep each from reaching the others. The queue and choosing and making a photo know nothing of each other, so each can be replaced alone: the media work of [0069](0069-media-work-anywhere.md) changed `making`, and touched no queue.

## Asking a Node

Each is a method of `content` on the Node's bus, which Central reaches over its link to the Node. Shapes: `contracts/node_queue.py`, and `ShowNow` in `central/photo_library/own_show.py`.

| Method | Does |
|---|---|
| `queues` | Every queue, each item with who added it and whether it is ready |
| `edit-queue` | A list of changes to one queue: add, move, replace, adjust (its time and crop), remove, clear |
| `skip` | What is up on these Frames is over; the next comes at once |
| `show-now`, `back-to-normal` | A Scene over these Frames, and back |

**The rules of an edit**

1. Its changes are made in order, all or none. A refusal names its reason, the change and the item.
2. An item is named by its id, never by its place, so an edit means the same however many items started while it was on its way.
3. The newest request wins, whoever makes it, except that an edit by a program cannot move, adjust, replace or remove what a person put there. `skip`, `show-now` and `back-to-normal` take anyone's word; they say who asked so that a Show now can name who started it. That the newest request wins is a working assumption: the owner has seen it written on the design and has not been asked about it alone.
4. A request repeated with the same `request` counts once, and is answered with the same ids. `only_if` refuses an edit made on a queue that has changed since.
5. An edit never waits for Immich. What it adds says `working` until it is ready, or `cannot` and why: it is gone, it is no photo, or its file cannot be read. An item that cannot be shown is passed over at its turn.
6. What someone asks for by name is shown, whatever the Scene and the fit rule say of it; one that does not fit is cropped at its middle unless the edit says where. Only the household's Never show list refuses it.
7. It keeps its place until it has had its turn, however often the Frame changes before its file is ready. The Node's own picks that are passed over are let go.
8. An item stays five seconds or longer, which is what the Player needs to prepare the next, and a queue holds 100.

**An item put first in the last seconds** before a change comes after the one about to start: the next picture is made ready up to five seconds before its turn, and then stands. It is not lost: it is the one after.

**A new Scene** replaces the Node's picks one for one as its own arrive. What was asked for stays.

**A Skip is seen once the next picture is decoded,** then with the usual fade; the Player had it decoded only from five seconds before its turn.

## Central and the console

Central keeps no copy of a queue. The Frame page's **Up next** asks Central, Central asks the Node over the link its web process already watches it by, and the answer on the page is the Node's own, read when it was asked for (`central/node_queues/`, routes in `central/node_queue_routes.py`).

| Ask of Central (`/v1/operator/frames/<id>/queue`) | Does |
|---|---|
| `GET` | The Frame's queues, or that its Node has no Photo source, or that it did not answer |
| `POST /edits` | One edit; the answer is the queue after it |
| `POST /skip`, `/back-to-normal` | As the Node's methods, on this Frame |
| `POST /show-now` | A saved Photo source on this Frame, for a time or until Back to normal |

- **Photos are named by Central's id,** never by Immich's: Central changes one for the other on the way. So only a photo of a saved Photo source of the same library can be added, and one the Node picked from elsewhere is listed without its picture.
- **Who asks** is a person when someone signed in pressed it, and a program for a token or a schedule. The Node is given Central's own word for a person, never their name; Central puts the name back when it reads.
- **No answer is not "no".** A question that got no answer may have been done. The page says so, and asked again it goes under the same `request`, which the Node takes once. While the link is down nothing is sent, so nothing is done late.
- **It is not pushed.** The page reads again every five seconds while it is open and after each change, each read one question to the Node.

## A Show now

It takes a Frame once it has a photo ready there, so the Frame never goes dark while Immich is asked. The everyday queue rests beneath it, whole, and takes up again with the picture that was up. A Show now with nothing that suits the Frame never takes it, and its queue says `none-found`. A Show now is one Frame's: asked of two Frames, each takes it when it is ready and can go back alone. A new one takes the old one's place once it has a photo ready, so the picture in between is the old one's. Each has a queue with an id of its own (`now.<which>.<frame>`), so an edit meant for one never lands in the next, and `queues` says who asked for it and when it ends.

## Two Frames and one photo

A photo that is up on one Frame waits on the other while that one has any other. With nothing else to show, it is up on both: twice on the wall is better than a dark Frame.

## With Immich away

The Node shows what it holds and then goes round its last picks, about eight photos a Frame. (0063's list went round twelve; two queues on a Frame now share the same memory.) What a person asked for waits, and once shown is not repeated. With Content itself stopped, the Player goes round the list it was last told.

## Costs and limits

- **Memory.** Files are kept of what is up, the next eight and the last four shown: thirteen a queue, whatever its length, and so at most twenty-six a Frame during a Show now (and thirty-nine for the moments one Show now takes over from another), against twelve before. Since [0069](0069-media-work-anywhere.md) each is 2 to 4 MB on a 4K Frame, and Content's limit is 224 MiB for it. Content's peak on one real Pi was 92 MiB shortly after a start, before both changes; `memory_peak:content` ([runbook](../runbook.md)) says what it is after.
- **Who asked is what the asker says.** The bus has no names of its own yet, so a program could call itself a person. Everything on the Pi, and Central, is Photo Wall's own today.
- **Who may ask:** programs on the Pi, and Central. The home network's read-only door can neither ask nor read an Immich id: those cross in method calls alone, and no stream keeps them.
- **Everything asked is in memory,** kept across a restart of Content, and gone when the Pi is off. A Pi that starts again has its Scene, not its edits.
- A Show now uses the library and the fit rule of the setup Central sent, so a Node that was never given a Photo source cannot have one.
- **Videos:** [0070](0070-videos-in-the-queue.md).
- **Not built yet, in this order:** videos a Pi plays as recorded, with no service; what stands out and faces found on the Pi; then Central's plan is taken out.
- **Left for later:** going back to the picture before, pausing, an item at a given time, one queue across several Pis.
