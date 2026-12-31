<!-- page-kind: decision -->
# 0044 — Content decides time, and Central claims Players

**Date:** 2026-12-29 · **Page kind:** decision · **Status:** accepted by the owner on 2026-12-29 ("I approve of this design"). Built so far: a covered show rests ([0058](0058-a-covered-show-rests.md)) and a Scene's pace ([0054](0054-pace.md)). **Layer:** domain (the parts, what each owns, and whose shows a Player plays). **Full page:** [Playback without slots](https://claude.ai/artifact/PSmwdrqYPHtdC2gKTaXPSt), private to the owner. **Amends:** [0006](0006-central-authority-and-stateless-players.md), [0016](0016-central-and-node-relationship.md) rule 3, and the parts of the [requirements](../requirements.md) named [below](#written-rules-this-changes).

**Decision owner:** the owner. His words are quoted; everything else is a design choice, revisable.

## The owner's words

| Words | Source | Kind | Taken as |
|---|---|---|---|
| "There is something nefarious in the idea that we are allocating “play slots” as a unit of time is bumping against reality once videos are included. It might be a worthwhile feature, but it should at least be configurable" | owner, 2026-12-24, chat | guidance | [rule 1](#design-rules) and [Pace](#pace) |
| "Nodes should be generally self-contained — eventually with their own native web server — and Central is merely an optional aggregation and coordination tool." | owner, 2026-12-24, chat | guidance | [rule 3](#design-rules) |
| "Yes, built last", with "while a node should be self-sufficient pxe nodes obviously require some central solution to host and serve their image. Don’t conflate the OS loading of pxe nodes with the runtime capabilities of the runtime app." | owner, 2026-12-29, page question 1 | requirement, reworded from his note | [R1](#requirement) |
| "Central always wins", with "I’m imagining this as a state of the node player, like how fpp has master bs remote. Maybe central can request/claim free players? And when central also serves as the pxe host, the claim process could trigger automatically after boot?" | owner, 2026-12-29, page question 2 | guidance | [Free and Claimed](#a-player-is-free-or-claimed) |
| "What does frame 3 show after the 45s video ends? Can we add configuration opens to — for example — hold the last frame (or the first) or loop the video?" | owner, 2026-12-29, page comment on the third pace | guidance | [when a video ends early](#when-a-video-ends-early) |
| "Configuration could also allow the shortest video to lead…" | owner, 2026-12-29, page comment on the third pace | guidance | [which one leads](#one-video-leads-which-one) |
| "Rest", with "Only visible content matters." | owner, 2026-12-29, page question 3 | guidance | [a covered show rests](#terms) |

## Requirement

**R1.** Once it is running, however it was loaded, a Node shows photos with no Central on the network.

Loading a Pi (its system and app reaching its memory) is a separate matter. It needs a boot host, which may be Central, or the Pi's own storage.

## Why the present model fails

A Scene is cut into equal turns first and filled second, so a video's length is an exception. Every show on a Player shares one timed list that is kept until its longest picture ends, so hour-long photos beneath a show of short videos filled the list and the videos dropped off the wall. [PR 179](https://github.com/mcurcio/photo-wall/pull/179) clears superseded lists; the sharing remains. Only Central can make a show.

## Design rules

1. **Content decides time.** A photo ends after its seconds, a video at its end, unless its Scene lets [the shortest video lead](#one-video-leads-which-one). Clock times ahead are forecasts, except those people set: a Schedule's start and end, a chosen end, a pause, a shared start or turn.
2. **Shows do not affect each other.** One show's length, count or failure never reaches another. The exception: a photo up in one is not put on a second Frame by another.
3. **Every show has one home**, where it was made: a Node or Central. A claim decides which side wins.

## Terms

| Term | Meaning |
|---|---|
| **Queue** | One Run's next pictures on one Frame, in order, each with its own length. Playing, resting, paused, repeating (cut off from Central) or over. It replaces timed offers and continuations. |
| **Resting** | What a covered Queue does: it plays nothing and keeps only its next picture ready, which starts from its beginning when uncovered. Schedules and room lights still follow the clock. |
| **Pace** | A Scene's rule for when its Frames move on ([below](#pace)). |
| **Free, Claimed** | A Player's state: whether Central's shows win on it. |
| **Held photo** | A photo belongs to one Frame from when it is next until it has left the screen. A resting Queue holds only its next; a repeating one holds all it repeats. |

## A Player is Free or Claimed

```mermaid
stateDiagram-v2
    [*] --> Free: the Pi starts
    Free --> Claimed: Central claims it
    Claimed --> Free: Central lets go, a person frees it on its page, or the Pi restarts
```

A Free Player plays its Node's own shows. On a Claimed one, Central's shows win on every Frame whatever the priority, and the Node's own rest unchanged. The owner's ideas are the two states, the claim and the automatic claim after boot; the other rows are proposals.

| When | What happens |
|---|---|
| A Pi starts and Central loaded it | Central claims it by itself |
| A Pi starts some other way | It is Free; a person claims it in Central |
| Central goes quiet while a Pi is Claimed | It repeats the photos it holds ([0032](0032-the-player-continues-centrals-plan.md)) and stays Claimed |
| The app crashes and restarts | Nothing changes: a claim, or its freeing, lasts until the Pi restarts |
| A person frees a Pi on its own page | It stays Free until claimed again in Central, or the Pi restarts |
| Central has nothing for a Frame, or its show ends while it is away | The Node's own shows play there |
| A show across several Pis loses one | The others carry on; no Frame waits for a Pi that left or went quiet |
| A Free Pi has no shows yet | It shows a page saying so, with its web page's address |

A claim changes shows only. Night off, power and picture settings stay as they were. A Node never waits for Central or for a claim (0016 rule 1).

## Parts

| Part | Where | Owns | Never |
|---|---|---|---|
| **Shows** | Node, and Central for its own | Scenes, Schedules, Runs; on the Node, the stack | Knows how long a photo or video lasts |
| **Choosing** | with the show's home | Which photos go in each Queue | Sets clock times or decides which show is on top |
| **Content** | open: next layer | Fetching and preparing photos | Decides where a photo shows |
| **Playback** | Node | Queues, what is up, when it ended, Skip and Pause | Chooses, reorders or replaces a picture |
| **Equipment** | Node | Frames, Positions, displays | Knows what is playing |
| **Coordination** | Central, optional | Claims, shows across Pis, their Frames in step, one console over every Node | Stops a Free Player, or makes a Claimed one wait for Central |

## Pace

| Pace | Frames move on | Gives up |
|---|---|---|
| **In step** (default; [PR 180](https://github.com/mcurcio/photo-wall/pull/180)'s behaviour) | Photos together; a video plays to its end, then its Frame rejoins at a photo | A photo after a video runs half to one and a half times its seconds |
| **Each on its own** | Each when its own picture ends | Frames drift apart |
| **One video leads** | Together, when the leading video ends | The longest makes every Frame wait; the shortest cuts longer videos |

### One video leads: which one

A Scene setting, used only with this pace. With only photos up, all Frames change after the photo's seconds. The default and how photos follow are proposals.

| Setting | All Frames move on when | Gives up |
|---|---|---|
| **The longest** (default) | The longest picture ends; nothing is cut | Shorter videos end early and have time to fill |
| **The shortest** | The shortest video ends; photos follow it, whatever their seconds | Longer videos never reach their end; a 5 s clip moves every Frame after 5 s |

### When a video ends early

A Scene setting, used only when the longest leads: what a Frame shows from its video's end until all Frames move on. Everywhere else a finished video goes straight to the next picture. The owner named the three choices; the default and the cut are proposals.

| Setting | The Frame shows | Gives up |
|---|---|---|
| **Hold the last picture** (default) | The video's last picture, still | A clip that ends on black or mid-movement holds that |
| **Show the first picture** | The video's first picture, still | A visible jump, unless the clip ends as it began |
| **Loop** | The video again from its start, as often as needed | The last repeat is cut when all move on; the first play is always complete |

## Written rules this changes

| Rule | Becomes |
|---|---|
| [0006](0006-central-authority-and-stateless-players.md): all durable state belongs to Central | A show's state lives at its home |
| [0016](0016-central-and-node-relationship.md#the-relationship) rule 3 (owner-written): "Central owns what should happen … A Node never invents intent" | Whoever made a show owns it. The Player still never alters a show |
| "Never show the same photo on two frames at the same time" (owner, 2026-10-11) | Holds on one Node always; across Nodes only among Frames playing Central's shows |
| [Requirements](../requirements.md#progression-visibility-and-target-control): a covered show advances unseen | It rests |
| [Requirements](../requirements.md#central-media-boundary): Players never contact Immich | Open: next layer |

These documents change with the step that builds each part, not with this record.

## Costs

- A clock time for a future picture becomes an estimate once videos are involved.
- While a Pi is Claimed, a show started on its own page waits until the Pi is freed or Central has nothing for that Frame.
- With very few photos, a Frame may repeat its own sooner.
- Central and the Players change together, over several releases.

## Order, and what the next layer answers

1. A Queue per show. First proof: short videos over hour-long photos.
2. Pace, in the Scene editor.
3. Shows on the Node, with Free and Claimed.
4. The Node's own web page.
5. Photos without Central, which meets R1.

The system layer comes next: the parts' interfaces; where a Node with no storage keeps its own shows; where a Node gets photos without Central; who sets power and picture settings without Central.
