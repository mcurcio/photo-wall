<!-- page-kind: knowledge -->
# 0068 — Media work, on the Pi or anywhere

**Date:** 2027-01-01 · **Page kind:** knowledge · **Status:** the first piece of work, a photo's picture, is built; not run on a real Pi. **Layer:** module. **Changes:** how [0067](0067-a-node-plays-its-own-queue.md)'s `making` gets its file, and [0063](0063-a-pi-keeps-a-show-of-its-own.md)'s choice of Immich's preview copy.

## What it is for

- Owner, 2027-01-01 (guidance): "the node should aim to do as much natively as it can, including doing any viable photo cropping and facial detection. But if an external media service is provided by Central, then the node may use that to offload processing. This also implies a part of Central that doesn’t need to be monolithic, because this media conversion utility could be a completely different scalable backend."
- Owner, same day (guidance): "A pi can theoretically produce anything by itself — it’s just a Linux computer, after all."
- Owner, same day (guidance): "Design it to be modular so we can revise and restructure later. Domain driven design".

Until now a Node showed Immich's preview of each photo, 1,440 pixels on its short side at most, on a 4K display too. Now it has a picture made from the original, as sharp as the Frame.

## The words

| Word | Meaning |
|---|---|
| **Media work** | One thing made from the library's photo or video: today a picture. It is asked for and answered; nothing is kept of it |
| **Picture** | The whole photo as an upright sRGB JPEG, large enough that the Frame's shape cut from it holds the Frame's pixels, and no larger than the photo was |
| **This Pi's media work** | The program each Pi has for it |
| **Media service** | The same program somewhere else, for any number of Nodes |

## The parts

```mermaid
flowchart LR
    subgraph pi [On the Pi]
        content["Content: making"] -->|"2. else a socket of its own"| here["photo-wall-media: door, bench"]
    end
    content -->|"1. HTTP and a key, when the setup names one"| there["Media service: door, bench"]
    content -->|"3. else the preview copy"| immich[Immich]
    here -->|original| immich
    there -->|original| immich
```

| Part of `media/work` | Knows | Never |
|---|---|---|
| `model.py` | What may be asked (`MediaWork`), and the five ways it can fail | How, or where |
| `picture.py`, `heif.py` | Pixels: the size, the turn, the colours; HEIC by the system's libheif | The library, a request |
| `alone.py` | One piece of work in a program of its own, which ends with it | What the work is |
| `bench.py` | The copy to start from, and how many pieces have room together | Who asks |
| `door.py`, `client.py` | The same question over HTTP, asked and answered | What is done with it |
| `service.py` | A media service's settings | A Node, a queue, Central's database |

`appliance/content/workshop.py` is the Pi's own entry, `appliance/content/making` who asks. The import contracts in `pyproject.toml` hold this: media work reaches no queue, no Node and no store, so it can be given more work, or moved, without touching either.

## The rules

1. **The service first, then this Pi, then the preview.** Whatever the reason a picture was not made, the next one is asked. The service has 20 seconds for a photo. One that does not answer is then left alone for a minute, so it holds up one photo a minute, eight ahead of their turn. When something else is wished for, such as a Show now, the photo in the making is given up.
2. **The connection is the work.** One question, one answer on one connection. Whoever hangs up stops the work, and whoever was cut off asks again: the same question has the same answer. So there are no job numbers and nothing to clean up. Work that takes minutes will also say how far it is, on the same connection.
3. **Each piece in a program of its own.** Its memory goes back whole, and a file that crashes a decoder takes nothing else along. A picture may take two minutes. Opening a photo's header, to know its size, is done in the program that answers; a crash there loses that one answer, and systemd starts it again.
4. **The Pi's own program runs only when asked.** systemd starts it at the first question and it ends a minute after the last. It does one piece at a time, at the lowest share of the processor and the disk, and is the first to go if memory runs out.
5. **Where the picture is cropped is not its business.** It gives the whole photo; the Player crops, so moving a crop makes no new file.

## The question

`POST /v1/picture`, with `PictureWanted` (`model.py`): the photo at its revision, and the Frame's shape and pixels. The answer is the JPEG, with its size in `Photo-Wall-Size`.

| Answer | Reason | Means |
|---|---|---|
| 410 | `gone` | The photo changed or was deleted |
| 422 | `unreadable` | Nothing can be made of this photo here |
| 502 | `library-away` | Immich does not answer, or refuses |
| 503 | `busy` | No room now |
| 500 | `lost` | The work ended without an answer |
| 401 | | Not the service's key |

`GET /healthz` tells anyone that the program runs.

**The photo's id crosses, its bytes come from Immich.** The service reads the library itself with a key of its own, so a Node sends no Immich key and no file, and the service needs no shared disk. Both must mean the same library: it checks the photo's revision, so another library's answer is `gone`.

## Turning a service on

The setup Central sends a Node names it (`media`: address and key), from Central's environment ([runbook](../runbook.md#a-media-service)). A Node of a release before this one does not know the word and refuses the whole setup. Central then sends it again without the word, and with it once the Node has started again, so updating a Node or going back needs no order. A service of another release than its Nodes' may not know their question: it says so, and the Node makes the picture itself. Without a service the setup is byte for byte what it was.

## Costs and limits

- **Memory on a Pi.** One 12-megapixel photo at 4K took 234 MiB on a cloud machine, all its programs together, for about a second; on a Pi it is not measured. The limit is 288 MiB. A picture is at most 2.5 MB (made less fine where it would be larger), and a Node with two Frames that each show a Show now holds fifty, so Content's limit goes from 128 to 224 MiB. A 4 GB Pi's fixed limits are then 3,960 MiB of its 4,045, so the smallest board that starts is now one that reports 3,968 MiB (it was 3,584). `memory_peak:media`, `memory_peak:content` and the two `oom_kill` readings say how it goes.
- **What a Pi does not take:** an original over 24 MB, and a photo over 12.6 megapixels that is not a JPEG. A larger JPEG is decoded at half its size or less, so a 16-megapixel one is a little softer than a 4K Frame could show. For those it shows the preview, unless a service makes them.
- **HEIC photos in HDR** (PQ or HLG), or in other colours than sRGB with no profile, are made by nobody: the preview is shown.
- **A picture that came from the preview stays** until the photo is next made ready; it is not made again when the service comes back.
- **The key and the pictures cross the home network unencrypted** when the service's address is `http`. Give it an `https` address where that matters.
- **Every picture is made again each time it is queued,** and two Frames that show one photo make it twice. A service could keep them; it does not yet.
- **Not built yet:** converting a video, then finding what stands out and finding faces on the Pi. What stands out and faces are each one more question and one more function beside `picture.py`. A conversion is more: it takes minutes and its file is large, so it needs its own time limit, its file handed over as a file, and room of its own, or photos would wait behind it. That is settled with the videos.
