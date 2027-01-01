"""Content on the Node (decisions 0063 and 0067): what its Frames show next, and why. One package for each thing
it knows, so each can be changed or replaced without the others:

| Part | Knows | Never |
|---|---|---|
| `queue` | what waits for a Frame, in order, and what may be done to it | Immich, files, Scenes |
| `programme` | which queue a Frame shows: the everyday one, or a Show now over it | how a photo is found |
| `choosing` | which photos of the library suit a Scene and a Frame | the order they show in |
| `making` | the file the Player shows, from the library's copy | why a photo was chosen |

`content` runs them together; `files`, `server` and `runner` are its disk, its door to the Player and its bus.
When a picture shows is the Player's to say, never Content's."""
