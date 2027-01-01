"""What a Node and its Frames are called, as its own page is told (decision 0064), and how a name is said
where both kinds can be meant. Contracts and pydantic only: the Node reads it.

Central sends `NodeNames` on the `display` line's desired bucket under NODE_NAMES_KEY: the names it uses itself
(central/fleet/node_names.py, frames.name). An older release's display line does not list the key, so Central's
link never sends it one (nodeapi/hub.py). A Node that was not told its names makes none up.

A Node and a Frame may have the same name ("Fireplace"). `node_said` and `frame_said` say which is meant; the
console's nodeSaid and frameSaid (central/console/src/domain/fed-frame.ts) are the same rule, held to these by
tests/test_names_everywhere.py.
"""
from __future__ import annotations

import re
from typing import Annotated, Final

from pydantic import Field

from contracts.node_output import OUTPUT_IDS
from contracts.wire_codec import encode
from contracts.wire_model import Model, decoded

NODE_NAMES_KEY: Final = "names"           # the display line's key, in its desired bucket
NODE_NAMES_BYTES: Final = 8192            # the largest value: four Frames' longest names, and a Node called by them all
SAID_MAX: Final = 1024                    # characters: the longest thing a Node is called

_FRAME: Final = re.compile(r"\bFrame\b", re.ASCII)    # as JavaScript reads \b
_NODE: Final = re.compile(r"\bNode\b", re.ASCII)


class FedFrameName(Model):
    """The Frame on a port, by name."""
    output_id: Annotated[str, Field(pattern="^(" + "|".join(OUTPUT_IDS) + ")$")]
    name: Annotated[str, Field(min_length=1, max_length=SAID_MAX)]


class NodeNames(Model):
    """`node`: what Central calls this Node. `frames`: each Frame it feeds, in its ports' order."""
    node: Annotated[str, Field(min_length=1, max_length=SAID_MAX)]
    frames: Annotated[tuple[FedFrameName, ...], Field(max_length=len(OUTPUT_IDS))] = ()


def encode_node_names(names: NodeNames) -> bytes:
    """Canonical JSON of at most NODE_NAMES_BYTES."""
    return encode(names.model_dump(mode="json"), NODE_NAMES_BYTES, "node_names_too_large")


def decode_node_names(raw: bytes) -> NodeNames:
    """ValueError("node_names") for anything else."""
    return decoded(NodeNames, raw, NODE_NAMES_BYTES, "node_names")


def node_said(name: str) -> str:
    """"Node Fireplace"; a name that says so already ("Hall Node") stays."""
    return name if _NODE.search(name) else f"Node {name}"


def frame_said(name: str) -> str:
    """"Frame Fireplace"; a name that says so already ("Frame 3") stays."""
    return name if _FRAME.search(name) else f"Frame {name}"


__all__ = ["NODE_NAMES_BYTES", "NODE_NAMES_KEY", "FedFrameName", "NodeNames", "decode_node_names", "encode_node_names", "frame_said",
           "node_said"]
