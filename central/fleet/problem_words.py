"""A problem in words, for a message read away from the console (decision 0050): a title that stands alone
on a phone, and what to do. Pure. The console's own words for the same needs are its own
(central/console/src/domain/node-words.ts and its neighbours): shorter, beside the page they are on. Every
alarm has a row here; tests/test_problems_seen.py fails when one is missing."""
from __future__ import annotations

from collections.abc import Collection, Mapping
from types import MappingProxyType
from typing import Final

from central.frame_status.model import StatusWord
from contracts.node_names import frame_said, node_said

# (layer, code) -> what is wrong, after the name of what it is wrong with; and what to do.
NODE_WORDS: Final[Mapping[tuple[str, str], tuple[str, str]]] = MappingProxyType({
    ("node", "offline"): ("is offline", "Check that it has power and that its network is up. It comes back by itself."),
    ("node", "too_hot"): ("is too hot", "It slows itself down, so pictures may stutter. Give it more air, a fan or a cooler place."),
    ("node", "start_failed"): ("could not start fully", "Open its page: it says where its start stopped."),
    ("node", "part_stopped"): ("has a part that stopped", "Something it needs has stopped. A reboot starts it again."),
    ("player", "stopped"): ("has a stopped Player", "Nothing new can be shown there. Open its page to restart the Player."),
    ("player", "not_responding"): ("has a Player that does not respond", "Open its page to restart the Player."),
    ("player", "out_of_open_files"): ("has a Player that ran out of open files", "Open its page to restart the Player."),
    ("player", "cannot_draw"): ("has a Player that cannot draw", "Open its page to restart the Player. If it comes back, reboot the Node."),
    ("port", "disconnected"): ("has a display that is not connected", "Check the cable between the Node and the display."),
    ("display", "not_responding"): ("has a display that does not answer", "Check that the display has power."),
    ("display", "off"): ("has a display that is off", "It should be on now. Check the display and its remote control."),
    ("display", "another_input"): ("has a display on another input", "Set the display to the input the Node is plugged into."),
})
CENTRAL_WORDS: Final[Mapping[str, tuple[str, str]]] = MappingProxyType({
    "not_planning": ("Central is not planning the show", "The Nodes carry on with what they have. Restart Central where it runs."),
    "job_failing": ("Part of Central's work keeps failing", "Central tries again by itself. If it goes on, restart Central where it runs."),
    "background_stopped": ("Central cannot reach any Node", "Its background service has stopped. Start it where Central runs."),
    "nodes_unreachable": ("Central cannot reach any Node", "The part of Central that talks to the Nodes does not answer. "
                          "If this stays, start its background service again where Central runs."),
    "no_instructions": ("Central has not told a Frame what to show", "Central sends it by itself once it can. "
                        "If this stays, start its background service again where Central runs."),
})
FRAME_WORDS: Final[Mapping[StatusWord, tuple[str, str]]] = MappingProxyType({
    StatusWord.NOT_SHOWING: ("is not showing a picture", "Open the Frame's page and press Find the cause."),
    StatusWord.GETTING_READY: ("is still getting ready", "Its Player keeps starting. Open the Frame's page to see why."),
    StatusWord.CANT_TELL: ("may not be showing a picture", "Central cannot tell what it shows. Open the Frame's page."),
})

WENT_BACK_WRONG: Final = "went back to its earlier version"


def node_words(name: str, layer: str, code: str, frames: tuple[str, ...]) -> tuple[str, str]:
    """Title and text of a problem of Node `name`; `frames`: the Frames it feeds, where its name
    does not say them."""
    wrong, advice = NODE_WORDS[layer, code]
    return f"{node_said(name)}{_of(name, frames)} {wrong}", advice


def went_back_words(name: str, version: str, frames: tuple[str, ...]) -> tuple[str, str]:
    """A Node that did not come up on `version` (decision 0053)."""
    return (f"{node_said(name)}{_of(name, frames)} {WENT_BACK_WRONG}",
            f"{version} did not come up on it, so Central put back the last version it ran well on. If its Frames "
            "stay dark, switch the Node off and on. Releases says why, and can install a version again.")


def central_words(code: str, frames: tuple[str, ...]) -> tuple[str, str]:
    title, advice = CENTRAL_WORDS[code]
    return title, advice if not frames else f"{', '.join(frames)}. {advice}"


def frame_words(name: str, word: StatusWord) -> tuple[str, str]:
    wrong, advice = FRAME_WORDS[word]
    return f"{frame_said(name)} {wrong}", advice


def _of(name: str, frames: tuple[str, ...]) -> str:
    """The Frames in brackets; nothing for the one Frame that has the Node's own name."""
    return "" if not frames or frames == (name,) else f" ({', '.join(frames)})"


def title_now(title: str, layer: str, code: str, name: str, frames: Collection[str]) -> str:
    """A kept problem's `title` with what it is about called what it is called now, `name`; as it was kept for
    Central's own, and for one whose words have changed since. `frames`: every Frame's name now. Frames in
    brackets under an older name are left out: which they were is no longer known."""
    of_frame = layer == "frame"
    rows = [wrong for wrong, _ in FRAME_WORDS.values()] if of_frame else [NODE_WORDS.get((layer, code), (WENT_BACK_WRONG, ""))[0]]
    wrong = next((wrong for wrong in rows if title.endswith(f" {wrong}")), None)
    if wrong is None:
        return title
    if of_frame:
        return f"{frame_said(name)} {wrong}"
    said, kept = title.removesuffix(f" {wrong}"), node_said(name)
    # Its own name may hold a bracket, so the Frames' begins after it while the title says it still.
    at = len(kept) if said == kept or said.startswith(f"{kept} (") else said.find(" (")
    return f"{kept}{_of(name, _named(said[at + 2:-1], frames) if at >= 0 else ())} {wrong}"


def _named(said: str, frames: Collection[str]) -> tuple[str, ...]:
    """The Frames in `said` ("Hall, Stairs") that have that name now; a name may hold a comma itself."""
    found: list[str] = []
    while said:
        name = max((each for each in frames if said == each or said.startswith(f"{each}, ")), key=len, default=None)
        if name is not None:
            found.append(name)
        said = said[len(name) + 2:] if name is not None else said.partition(", ")[2]
    return tuple(found)


__all__ = ["CENTRAL_WORDS", "FRAME_WORDS", "NODE_WORDS", "central_words", "frame_words", "node_words", "title_now", "went_back_words"]
