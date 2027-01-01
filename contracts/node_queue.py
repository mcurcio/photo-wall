"""The queues of a Node, in the two languages spoken about them (decision 0067).

**To the Player** (`NodeQueues`, on the `content` line's state bucket under `NODE_QUEUES_KEY`): for each Frame,
what is up and what comes next, as files it can show. It holds no Immich id and no key: anyone on the home
network may read it (the read-only door).

**To whoever asks** (`QueueView`, `EditQueue`, `Skip`…, each a method of `content`): what is in each queue and
what may be done to it. A photo is named by its own id in the library (`show`), so these cross in a method call
alone, never in a stored value. Only the Node writes a queue; everyone else asks, and is told `done` or a named
reason.
"""
from __future__ import annotations

from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, Field, model_validator

from contracts.identifiers import IDENTIFIER_PATTERN, Identifier, Instant
from contracts.models import Model, OutputBinding, PhotoCrop, Positive, Variant
from contracts.wire_codec import encode
from contracts.wire_model import decoded

NODE_QUEUES_KEY: Final = "queues"         # state: NodeQueues
NODE_QUEUES_BYTES: Final = 64 * 1024
AHEAD: Final = 8
"""How many items of a Frame's queue are made ready, and told to the Player, ahead of their turn."""

ItemId = Annotated[str, Field(pattern=r"^[a-z0-9]{1,32}$")]
"""One item of one queue, for as long as it exists; a photo queued twice is two items."""
QueueId = Annotated[str, Field(pattern=rf"^(everyday|now\.[a-z0-9]{{1,32}})\.{IDENTIFIER_PATTERN}$")]
"""`everyday.<frame>`, or `now.<which Show now>.<frame>`: a Show now's queue is another with each one."""

SECONDS_MIN: Final = 5
SECONDS_MAX: Final = 86_400
Seconds = Annotated[float, Field(ge=SECONDS_MIN, le=SECONDS_MAX, allow_inf_nan=False)]
"""How long an item stays. The least is what the Player needs to prepare the next one."""

OWN_PREFIX: Final = "own-"
"""Every layer the Player makes from a queue of the Node's has an id that starts with it; none of Central's does."""


def turn_id(item: str, turn: str) -> str:
    """The id of the layer that shows `item` in one of its turns."""
    return f"{OWN_PREFIX}{item}.{turn}"


def item_of(assignment_id: str) -> str | None:
    """The item a layer shows; None for a layer of Central's."""
    return assignment_id.removeprefix(OWN_PREFIX).partition(".")[0] if assignment_id.startswith(OWN_PREFIX) else None


# To the Player ------------------------------------------------------------------------------------------


class ReadyItem(Model):
    """One item made ready. `seconds`: its turn, the cross-fade into the next included. A video's begins with the
    cross-fade that brings it, for it plays from there: with its own length it is seen whole. In a longer turn it
    starts again."""
    id: ItemId
    variant: Variant
    crop: PhotoCrop
    seconds: Seconds

    def ends(self, start: float, fade_in: float) -> float:
        """When a turn that begins to show at `start` is over."""
        return start + self.seconds + (fade_in if self.variant.duration is None else 0)

    @property
    def longest_lead(self) -> float:
        """The longest cross-fade its turn has room for: a video's turn holds both of its own."""
        return self.seconds / (1 if self.variant.duration is None else 2)


class FrameQueue(Model):
    """`up`: what the Frame shows, or showed when something else took it; None once it was skipped. `items`: what
    follows, in order. `lead`: the cross-fade between two."""
    output_id: Identifier
    up: ReadyItem | None = None
    items: tuple[ReadyItem, ...] = Field(default=(), max_length=AHEAD)
    lead: float = Field(default=0, ge=0, allow_inf_nan=False)

    def listed(self) -> tuple[ReadyItem, ...]:
        return self.items if self.up is None else (self.up, *self.items)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        listed = self.listed()
        if not listed or len({item.id for item in listed}) != len(listed):
            raise ValueError("a queue lists each item once, and at least one")
        if any(self.lead > item.longest_lead for item in listed):
            raise ValueError("a queue's lead exceeds a turn")
        return self


class NodeQueues(Model):
    """`player_id` and `bindings`: this Node's Player and its Frames as Central last placed them."""
    player_id: Identifier
    bindings: tuple[OutputBinding, ...]
    queues: tuple[FrameQueue, ...] = ()

    @model_validator(mode="after")
    def one_queue_a_frame(self) -> Self:
        outputs = [binding.output_id for binding in self.bindings]
        queued = [queue.output_id for queue in self.queues]
        if len(set(outputs)) != len(outputs) or len(set(queued)) != len(queued) or not set(queued) <= set(outputs):
            raise ValueError("each queue is one bound Frame's")
        return self


def encode_node_queues(queues: NodeQueues | None) -> bytes:
    """Canonical JSON of at most NODE_QUEUES_BYTES; null: this Node has nothing of its own to show."""
    return b"null" if queues is None else encode(queues.model_dump(mode="json"), NODE_QUEUES_BYTES, "node_queues_too_large")


def decode_node_queues(raw: bytes) -> NodeQueues | None:
    """ValueError("node_queues") for anything else."""
    return None if raw == b"null" else decoded(NodeQueues, raw, NODE_QUEUES_BYTES, "node_queues")


# To whoever asks ----------------------------------------------------------------------------------------

QUEUES_METHOD: Final = "queues"                   # content.method.*: null -> QueuesView
EDIT_QUEUE_METHOD: Final = "edit-queue"           # EditQueue -> Edited | Refused
SKIP_METHOD: Final = "skip"                       # OnFrames -> Done | Refused
SHOW_NOW_METHOD: Final = "show-now"               # central/photo_library/own_show.py ShowNow -> Done | Refused
BACK_TO_NORMAL_METHOD: Final = "back-to-normal"   # OnFrames -> Done | Refused
ASK_BYTES: Final = 64 * 1024
ANSWER_BYTES: Final = 200 * 1024

QUEUE_MAX: Final = 100
"""The most items one queue holds."""
CHANGES_MAX: Final = 100

def _canonical(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise ValueError("not a photo's id") from None


PhotoId = Annotated[str, Field(max_length=64), AfterValidator(_canonical)]
"""A photo's id in the library, in its one spelling: it is compared with the household's Never show list."""


class Asker(Model):
    """Who asks, as the asker says. A `program` acts for nobody in particular (Central keeping Nodes in step); an
    edit of its cannot undo what a `person` put in a queue. The other methods take anyone's word."""
    kind: Literal["person", "program"]
    name: str = Field(min_length=1, max_length=64)


class NewItem(Model):
    """`show`: the photo's id in the library. Left out, the Scene says how long it stays and the Node where it
    is cropped."""
    show: PhotoId
    stays: Seconds | None = None
    crop: PhotoCrop | None = None


class Place(Model):
    """Where items go: first, last, or beside one that is there."""
    at: Literal["first", "last", "before", "after"]
    item: ItemId | None = None

    @model_validator(mode="after")
    def beside_something(self) -> Self:
        if (self.item is None) != (self.at in ("first", "last")):
            raise ValueError("before and after name an item; first and last do not")
        return self


class Add(Model):
    do: Literal["add"] = "add"
    items: tuple[NewItem, ...] = Field(min_length=1, max_length=QUEUE_MAX)
    to: Place = Place(at="last")


class Move(Model):
    """The items, in the order given, together at their new place."""
    do: Literal["move"] = "move"
    items: tuple[ItemId, ...] = Field(min_length=1, max_length=QUEUE_MAX)
    to: Place


class Replace(Model):
    do: Literal["replace"] = "replace"
    item: ItemId
    by: NewItem


class Adjust(Model):
    """How one item shows from now on, as a whole: what is left out is the Scene's and the Node's again."""
    do: Literal["adjust"] = "adjust"
    item: ItemId
    stays: Seconds | None = None
    crop: PhotoCrop | None = None


class Remove(Model):
    do: Literal["remove"] = "remove"
    items: tuple[ItemId, ...] = Field(min_length=1, max_length=QUEUE_MAX)


class Clear(Model):
    """Everything that waits; asked by a program, all but what a person put there."""
    do: Literal["clear"] = "clear"


Change = Annotated[Add | Move | Replace | Adjust | Remove | Clear, Field(discriminator="do")]


class EditQueue(Model):
    """Changes to one queue, made in order, all or none. `request`: a repeat of one already taken changes nothing.
    `only_if`: refuse it if the queue was edited or topped up since this version."""
    request: Identifier
    by: Asker
    queue: QueueId
    changes: tuple[Change, ...] = Field(min_length=1, max_length=CHANGES_MAX)
    only_if: int | None = Field(default=None, ge=0)


class OnFrames(Model):
    """Something asked of Frames of this Node."""
    request: Identifier
    by: Asker
    frames: tuple[Identifier, ...] = Field(min_length=1)


Reason = Literal[
    "unreadable",            # not a request this release knows
    "no-source",             # no photo source was picked for this Node, or it is in another library
    "unknown-frame",         # no Frame of this Node has that id
    "unknown-queue",         # the queue has ended, or never was
    "item-gone",             # it has started, or was taken out
    "never-show",            # the household said never to show it
    "placed-by-a-person",    # a program may not undo it
    "queue-full",
    "changed-since",         # `only_if` names an older version
    "nothing-on-screen",     # the Frame shows nothing of its queue now
    "nothing-next",          # nothing that follows is ready
    "already-over",          # it was to end before now
]


class Refused(Model):
    """`change`: which of an edit's changes, counted from 0; `about`: the item or photo it was refused for."""
    done: Literal[False] = False
    reason: Reason
    change: int | None = None
    about: Identifier | None = None
    queue: QueueView | None = None


class Done(Model):
    done: Literal[True] = True


Why = Literal["gone", "not-a-photo", "unreadable", "needs-a-media-service"]
"""Why an item cannot be shown."""
Picks = Literal["fine", "none-found", "unreachable", "refused"]
"""What became of the last the Node looked for: nothing suits, or the library is away or refuses."""


class ItemView(Model):
    """`added_by`: None for a pick of the Node's own. `ready`: `waiting` until it is among the next AHEAD;
    `cannot`, with `why`, is passed over at its turn. `crop`: as asked for; None: where the Node puts it. `plays`: a
    video's own length, once the Node knows the item is one; it stays that long unless asked otherwise."""
    id: ItemId
    show: Identifier
    stays: Seconds | None = None
    crop: PhotoCrop | None = None
    added_by: Asker | None = None
    ready: Literal["yes", "working", "waiting", "cannot"] = "waiting"
    why: Why | None = None
    plays: Positive | None = None


class ShownNow(Model):
    """What a Show now's queue came from: the request, who made it, and when it ends by itself."""
    request: Identifier
    by: Asker
    until: Instant | None = None


class QueueView(Model):
    """`on_top`: of the Node's own queues, the one its Frame shows when nothing of Central's plan is over it;
    `on_screen`: its item `up` is what the Frame shows now. `seconds`: how long an item with no time of its own stays.
    `tops_up_below`: the Node adds its own picks, at the end, while fewer wait. `show_now`: None for the everyday
    queue."""
    id: QueueId
    frame_id: Identifier
    on_top: bool
    on_screen: bool
    version: int = Field(ge=0)
    seconds: Seconds
    tops_up_below: int
    picks: Picks = "fine"
    show_now: ShownNow | None = None
    up: ItemView | None = None
    items: tuple[ItemView, ...] = ()


class QueuesView(Model):
    queues: tuple[QueueView, ...] = ()


class Edited(Model):
    """`added`: the ids given to the items added and put in another's place, in the order asked; the same again when
    the request is repeated."""
    done: Literal[True] = True
    added: tuple[ItemId, ...]
    queue: QueueView


Refused.model_rebuild()


def encode_ask(ask: Model) -> bytes:
    return encode(ask.model_dump(mode="json"), ASK_BYTES, "ask_too_large")


def encode_answer(answer: Model) -> bytes:
    return encode(answer.model_dump(mode="json", exclude_none=True), ANSWER_BYTES, "answer_too_large")


def decode_answer[A: Model](kind: type[A], raw: bytes) -> A | Refused:
    """What a method answered: `kind`, or why it was refused. ValueError("answer") for anything else."""
    try:
        return decoded(Refused, raw, ANSWER_BYTES, "answer")
    except ValueError:
        return decoded(kind, raw, ANSWER_BYTES, "answer")
