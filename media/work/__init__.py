"""Media work (decision 0069): one thing made of one of the library's photos, for whoever asks. It knows the library
and the picture, and never a Scene, a queue or a Frame's name, and it keeps nothing that cannot be made again.

| Part | Knows | Never |
|---|---|---|
| `model` | what may be asked, and every way it can fail: `MediaWork` | how it is done |
| `picture` | the pixels: from a file to a picture of a size. Pure | where the file came from |
| `heif` | reading a phone's HEIC with the system's libheif | anything else |
| `bench` | `MediaWork`, done here: fetch the best copy, then work it in a program of its own that ends | who asked |
| `door` | `MediaWork` over HTTP, for others | how it is done |
| `client` | `MediaWork`, asked of a door | how it is done |

The same parts run on a Pi (appliance/content/workshop.py) and as a service anywhere (`service`); only what they are
given differs."""
