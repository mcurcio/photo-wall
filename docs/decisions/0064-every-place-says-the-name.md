<!-- page-kind: decision -->
# 0064 — Every place says a Node's and a Frame's name

**Date:** 2027-01-01 · **Page kind:** decision · **Status:** built for the owner's review; merging accepts it. **Layer:** domain rule (how a Node and a Frame are named to a person), with one value sent to a Node. **Builds on:** [0062](0062-a-node-has-a-name-people-use.md) (a Node's name), [0055](0055-a-page-on-each-pi.md) (each Pi's page), [0050](0050-tell-a-person-when-something-stays-wrong.md) (notifications).

**Decision owner:** the owner, 2027-01-01: "I renamed the node and frame, so I’m going to complain loudly from now if I ever see the UI refer to either by anything other their name". Every rule and word below is the agent's reading of that, and can be changed.

## The problem

Central already had one name for each Node (0062) and each Frame. Many places did not use it: the boards that say how photos fit named Frames by id, a Pi's own page and Home Assistant named the Node from its serial, kept problems and notifications held the name of the day they began, and several sentences fell back to an id where a name was not at hand. A person who names a Node and its Frame alike ("Mantel") also could not tell which one a sentence meant.

## Decision

1. **A person reads the name and nothing else.** Where a Node or a Frame is not known, the words are "Unknown Node" and "Unknown Frame", never an id. A serial, an id or a port shown under its own label, as a fact of the hardware, stays.
2. **Central makes every name.** A Node's comes from `central/fleet/node_names.py`, a Frame's from `frames.name`. Everything else is told.
3. **Where both kinds can be meant, the word says which:** "Node Mantel", "Frame Mantel". A name that holds the word already ("Hall Node", "Frame 3") stays as it is. Where only one kind can be meant (a page's title, a column headed Frames, Install), the name stands alone.
4. **A rename reaches everywhere.** The console and Central's lists at once, a Node's page and Home Assistant at their next read, and the problems already listed, over or not.

### Where it lives

| Part | Home |
|---|---|
| The "which kind" rule | `contracts/node_names.py` (`node_said`, `frame_said`); the console's copy is `domain/fed-frame.ts` (`nodeSaid`, `frameSaid`), and a test holds the two equal |
| What a Node is told | `NodeNames`, one value (`names`) on the display line: its own name and each port's Frame. Central sends it again when a name changes |
| A Frame's name in the console | `domain/fed-frame.ts`; `FrameNames` (`domain/frame-names.tsx`) gives it to what reads Frames by id, so no page can forget to |
| A problem's title by the names of now | `title_now` (`central/fleet/problem_words.py`) |
| Home Assistant's devices | `custom_components/galleria`: a device takes the name Central lists, and follows it |
| What catches a place that goes around it | `tests/test_names_everywhere.py` reads the console's source for a name made of an id; `tests/browser/test_names_everywhere_browser.py` renames everything and reads every page |

## What it costs, and what it leaves

- **A Node's page needs the new release on that Node.** Until it is told its name, a page is titled "This Pi", with the end of its serial under it. So is a Node with this release under an older Central.
- **Anyone on the home network can read the names** on a Node's page: a name is no more private than the port it replaces.
- **Home Assistant keeps every entity id.** It makes one only when it first adds an entity. A name a person gave a device in Home Assistant itself still wins there. A Node and a Frame with one name are two devices with one name; each device's model says which ("Raspberry Pi 5", "Frame").
- **A kept problem that lists Frames renamed since** drops those Frames from its title: which they were is not kept. A message not sent yet takes the names of the moment it is sent.
- **Left as they are:** server logs, metrics' `serial` label and page addresses use ids, because they must not change with a name. The picture a Node draws when it cannot show a photo names the port and a code.

## Alternatives not taken

- **Keep both names in every sentence** ("Mantel, Frame 1"). It is what the owner asked not to see.
- **Say the kind only when the two names are equal.** The same sentence would read differently from house to house, and change with a rename.
- **Let a Node work its name out from its Frames.** It would be a second naming rule, and wrong for a Node a person named.
