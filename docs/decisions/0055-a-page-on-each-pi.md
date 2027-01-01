<!-- page-kind: decision -->
# 0055 — A page on each Pi

**Date:** 2026-12-31 · **Page kind:** decision · **Status:** proposed; built in the same pull request, not yet run on a Pi. **Layer:** service (one new program on the Node) and its module. **Builds on:** [0037](0037-each-layer-states-itself.md) and [0038](0038-the-node-api-and-what-each-view-shows.md) (each layer states itself on the Node's bus), [0019](0019-debian-packaging-with-debhelper.md) (one package per Node context).

**Decision owner:** the owner. Merging accepts it.

## The owner's words

| Words | Source | Kind |
|---|---|---|
| "Nodes should be generally self-contained — eventually with their own native web server — and Central is merely an optional aggregation and coordination tool." | owner, 2026-12-24 | guidance |
| "I also like the idea of self sufficient pi's, but I want to get meaty implementation PRs in the morning and not just design proposals." | owner, 2026-12-31 | guidance |

## The problem

When Central is down, or a Pi cannot reach it, nothing says how that Pi is. The console is Central's. The card on a dark screen says one line, only for a screen with nothing on it. The Pi already knows the rest: each layer states itself on the Pi's own bus, and any reader may ask.

## Decision

Each Pi serves one page, `http://<the Pi's address>/`. It shows, for that Pi alone:

| Part | What it says | Whose word it is |
|---|---|---|
| Top line | "Nothing on this Pi needs you", "2 things need you", "Starting" or "Can't tell" | the one rule for who needs a person ([below](#one-home-for-each-rule)). It never says that all is well while something is not known |
| Each HDMI port | connected or not; "Showing this photo since 14:02", or no picture and why; the Display's last answer | port, Display, Player |
| Central | "Answers" or "Does not answer", asked by the page itself | the page's own fact, as 0038 has it for every reader. It is not the console's Online, which is Central's word on its link to this Pi |
| Node, Player | the state, each thing wrong, what to do | HostCore, the app broker |
| Recent faults | what still holds first, then the newest, twelve in all, with when each began and ended, and since when the list goes back | the same layers' records, already kept on the bus |

**It only reads,** but for three buttons added since: All off, All on and Resume schedule for this Pi's Frames ([0061](0061-night-off-buttons-on-the-pis-page.md)). No setup, no sign-in.

## How it runs

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as systemd (port 80)
    participant P as photo-wall-page
    participant N as The Pi's own bus
    participant C as Central
    B->>S: GET /
    S->>P: start it, hand over the socket
    P-)C: does Central answer? (on its own thread, at most every 15 s)
    P->>N: the newest statement of each layer, and its last records
    N-->>P: what is stored
    P-->>B: the page
    loop every 10 s, while the tab is in view
        B->>P: GET /
        P-->>B: the page
    end
    Note over P: a minute with no visit: it ends
```

| The page | |
|---|---|
| Takes | `GET` and `HEAD` of `/`, and a press as `POST` of `/holds` (0061); the bus as its user `page`; Central's address from `/etc/photo-wall/public.json` |
| Gives | one HTML page |
| Never | writes, asks a layer for anything but a press, waits for Central, names an address |

| Setting | Value | Why |
|---|---|---|
| Listens on | `0.0.0.0:80`, IPv4 only | as the read-only door does |
| Ends after | 60 s with no visit | no memory while nobody looks |
| After a crash | starts again after 2 s, slowing to 60 s, for ever | a page that stays away until a reboot is worse than a slow one |
| Memory | 96 MiB cap, no swap, first to go when memory runs out | the wall comes first |
| CPU | at most half of one core | the same |

- **Nothing runs while nobody looks.** systemd holds port 80 and starts the page on the first visit; it ends after a minute without one. So it costs no memory in normal use. Its cap is one line in the base slice and takes the last room that slice has: the next program there must raise the slice.
- **It is a process of its own.** HostCore is root and the app broker starts the Player; neither may answer the home network. The page's user has no privileges, its sandbox can write nothing, and the wall never depends on it: nothing waits for it, and the Node does not call itself unwell when the page fails.
- **It reads stored messages one at a time,** as the bus's user `page`, which may read what the Pi's read-only door may and call the one method of 0061, so the bus itself refuses it every write and every other method. It makes no consumer, stream or key, so it takes none of the bus's fixed room (17 streams, 12 consumers each).
- **One reading serves every visitor** for 2 seconds, however many ask. At most 16 connections are open, each with 3 seconds to ask and 10 seconds in all. When all are taken, the one that has said nothing for longest makes room, so nobody blocks the page by staying silent. One machine that keeps asking in all 16 still can; it costs the wall nothing, since the page's CPU and memory are capped.
- **It answers to an address or a home name only:** `192.0.2.7`, `node-28d0c1`, or a name ending in `.local`, `.lan`, `.home`, `.home.arpa`, `.internal` or `.localdomain`. Any other name gets 421. Otherwise a web site could point its own name at the Pi and read the page through a visitor's browser. The cost: a Pi given a name under the owner's own domain is not served by that name.
- **The page is HTML made on the Pi**, with the console's colours and words. A small script asks for it again every 10 seconds while the tab is in view, and says so when the Pi stops answering. It works without script too.

## One home for each rule

| Rule | Home | Before |
|---|---|---|
| How a layer's word reads | `contracts/layers.py` | same |
| Why nothing is drawn | `contracts/fault_order.py` | same |
| Why a port has no picture | **`contracts/port_shows.py`** | `central/fleet/nothing_drawn.py`, which the Pi may not import |
| Who needs a person, and how badly | **`contracts/needs.py`** | `central/fleet/needs_you.py`. It keeps what only Central knows: Offline, spares, a request under way |
| The words people read | the console's `*-words.ts` | same; the Pi's copy is held to them by a test, because a Pi's package cannot carry console source |

**One gap closed.** 0038 says that each change of a port's or a Display's statement is also a record; the code only put the state. The display controller now writes them (`display.record.port`, `display.record.display`), so a cable that was out for a minute shows under Recent faults. Central keeps every record a Pi writes, so these reach its events too. A cable with a loose contact costs a few records each time it flaps; nothing slows that down.

## When something is not known

- **The top line says "Can't tell"** while a picture is missing but not yet overdue (two minutes), while nobody has said whether a dark port is meant to be dark, and while any layer cannot tell. A Display that cannot say whether it is on does not count: many never can.
- **How far back Recent faults goes:** to the oldest change of any layer the bus still holds, or, once a layer has more than its last 128 messages, to where that layer's reading begins. With no record at all it says "None recorded", never that there was no fault. A fault begins when its layer says it did, so "had no picture" counts from when the picture went, not two minutes later.
- **A Frame the Player gives a reason for** (its photo has not arrived) is listed while it holds. Past ones are not recorded, so they are not listed.
- **A port where Central places no Frame** is not listed at all: a spare cable is nobody's trouble.
- **The bus starts again:** it is empty until each layer states itself anew, which takes seconds. Which Frame is on a port comes only from Central, so with Central away the page says it has not been told, and does not call a pulled cable there somebody's job.
- **A layer stopped:** its unit leaves "Can't tell". A fault it stated is neither ended nor still so: the list says that it cannot be told.
- **A layer hangs without stopping:** its last word stands. The page cannot see that, and neither can any other reader.
- **The clock is not set** (the kernel's word), **or was set after a fault began:** that time is left out, never shown wrong. Since when a photo shows is Central's clock, so it stays. Times are drawn in the browser's own zone.

## Memory, measured

| What | Reading |
|---|---|
| The program's peak, every shared library page counted as its own | 46.4 MiB |
| Of that, memory nobody shares | 27.9 MiB |
| While nobody looks | 0 |

Read on an x86-64 cloud machine with Python 3.13, over a real bus with 240 records, with visitors at once and Central asked over TLS. **Not yet measured on a Pi.** The first visit took 1.2 s there; a Pi will be slower.

## What anyone on the home network can see

There is no sign-in, so the page shows nothing private:

- **Shown:** the Node's name and its Frames' (since [0064](0064-every-place-says-the-name.md); before it, the last six characters of its serial), its kind and release, each layer's state and faults, the display's name, since when a photo has been showing.
- **Never shown:** photos, their names or ids; Central's or any other address; the full serial, tokens, logs.

The Pi's read-only door (port 4280) already gives the same network each layer's statements, in more detail. Only whether Central answers is new here.

## Alternatives

| | Gives up |
|---|---|
| **A small process started on demand (chosen)** | the first visit takes about a second or two while it starts |
| The same, always running | its memory all day on a 4 GB Pi, for a page rarely open |
| A web server inside HostCore | the program that reboots the Pi, as root, would read requests from the network |
| Static files, and the browser reads the door itself | every reading rule written again in JavaScript, and "is Central reached" could not be asked |
| A framework (FastAPI, aiohttp) | a new package and its memory in the base image, for one page and two methods |

## What this leaves

- **A Frame's name.** Central does not tell the Pi what its Frames are called, so the page names the HDMI port. Sending the name is a small later change to the Frame's document.
- **Finding the page.** By address, or from the console's page for that Node. The console offers the link for every Node, and on a Pi with an older release it opens nothing. A name such as `node-28d0c1.local` needs an mDNS responder, which the base does not have.
- **Loopback is trusted.** The page signs in to the bus as `page`, which can write nothing. But the bus lets any program on the Pi connect with no name and write, so code that broke into this process could do that too. Closing that is the bus's own change.
- **Plain HTTP.** With nothing private, and nothing to press that anyone on the network may not, TLS would protect only against someone changing what is shown.
- **More controls** than 0061's three are their own decision, sign-in included.
