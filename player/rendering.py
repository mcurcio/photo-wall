"""Platform-independent rendering boundary; no transport or media selection.

A native implementation (player/plane_renderer.py) is driven only from its owning thread, the
Player's GLib main loop, where its screens, GPU context and decoders' handoffs live. Every method is
bounded: preroll/presentation may report pending while native work continues asynchronously.
"""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from uuid import uuid4

from contracts.frame_fit import OutputSize, place_box
from contracts.models import AppliedCalibration, Calibration, Layer, OutputBinding
from contracts.room_light import RoomLightsDocument


@dataclass(frozen=True)
class LocalLayer:
    layer: Layer
    path: Path | None
    # The layer's look when the composition was made (the planning tick's time, or the drawn
    # frame's in an acknowledgment); a renderer draws `player/look.py` `look` at its frame time.
    position: float
    alpha: float


@dataclass(frozen=True)
class OutputComposition:
    binding: OutputBinding
    layers: tuple[LocalLayer, ...] = ()
    fallback: bool = False
    # Plan time less this machine's monotonic time, so a renderer reads its layers at the time of
    # the frame it draws (player/look.py). None: a still composition, drawn as its layers say
    # (a fallback: black, or a kept photo at full strength).
    timebase: float | None = None
    # The Frame's layers that start after `layers` and are not drawn yet, as the executor holds
    # them: what the Frame draws next, which player/look.py's seam rule reads so a layer never
    # fades out to the picture it already shows. Not part of `request`: it is not drawn.
    following: tuple[Layer, ...] = ()
    # The picture the Frame showed alone at full when the executor made this composition (player/
    # look.py `alone` of the composition its Output last acknowledged drawing); None: none. Read by
    # the seam rule, so the executor and the renderer look a composition alike. Not part of `request`.
    shown: Hashable | None = None

    @property
    def calibration(self) -> Calibration:
        """The Frame's calibration: its binding's, the one home of the fit a composition is drawn
        with, so a layer prepared ahead on the same binding is fitted as its frames draw it."""
        return self.binding.calibration

    @property
    def request(self) -> tuple:
        """What the composition asks to be shown, apart from how it looks at a time (each layer's
        position and alpha, the timebase): its binding (the calibration with it), whether it is a
        fallback, and each layer as planned (its timing, fades, priority and crop too) with its
        file, bottom to top. The one home of "the same composition" (`Renderer.present`; the
        executor waits for a draw by it, player/executor.py)."""
        return self.binding, self.fallback, tuple((local.layer, local.path) for local in self.layers)

    @property
    def looked_by(self) -> tuple:
        """All that how it looks at a plan time is worked out from, over time (`look_at`): what it
        asks, and what the seam rule reads beside it. The one home of "looks the same at the same
        plan time", for whoever keeps an answer about it (player/plane_renderer.py)."""
        return self.request, self.following, self.shown


@dataclass(frozen=True)
class PrepareResult:
    status: Literal["prepared", "pending", "failed"]
    code: Literal["none", "decode", "capacity"] = "none"


@dataclass(frozen=True)
class CapacityResult:
    available: bool
    # A native adapter may set this only for a separately qualified device profile.
    qualified: bool = False


@dataclass(frozen=True)
class PresentationResult:
    status: Literal["presented", "pending", "failed"]
    code: Literal["none", "decode", "capacity"] = "none"
    # Native draw acknowledgment: the actual drawn snapshot and local monotonic
    # completion time. None denotes immediate candidate presentation (simulators).
    composition: OutputComposition | None = None
    presented_at: float | None = None
    # Logical composition stays independently authorized; this is the actual output transform.
    applied_calibration: AppliedCalibration | None = None


class Renderer(Protocol):
    gl_renderer: str | None  # GL_RENDERER once a GL context exists; None without GL
    can_draw: bool  # False only for UnavailableRenderer: a part could not be made, so no picture ever is

    def set_node(self, serial: str | None) -> None: ...   # the Node's serial; None: none (a demo)

    def set_room_lights(self, document: RoomLightsDocument) -> None: ...   # every Output draws with it

    # Prepared: ready to be drawn on `binding`'s Frame, whose fit and profile the plane renderer
    # finishes the layer's picture for ahead of its first frame (player/plane_renderer.py).
    def prepare(self, layer: LocalLayer, binding: OutputBinding) -> PrepareResult: ...

    def capacity(self, compositions: tuple[OutputComposition, ...]) -> CapacityResult: ...

    # "presented" answers `composition`'s request alone (`OutputComposition.request`), never what
    # was shown for another; one that cannot show it yet answers "pending".
    def present(self, composition: OutputComposition) -> PresentationResult: ...

    def release(self, assignment_id: str) -> None: ...

    # The shell grant (its id's text) `output_id`'s last presented commit was drawn under; None while
    # none was (no screen, a candidate's ground only): what the Player's `impeded` report names
    # (player/impediment.py), so Display Host counts it only while that grant is admitted.
    def drawn_grant(self, output_id: str) -> str | None: ...

    def drawn_aspect(self, output_id: str) -> float | None:
        """The Frame's shape (width over height) `output_id`'s last presented commit was drawn at: its
        Placement's `aspect` (player/plane_renderer.py `_Setting.placement`); None before one, and
        after a candidate's ground, as `drawn_grant`."""
        ...

    # Whether `output_id`'s last presented commit drew a pattern ground (a test pattern, a
    # calibration target or a commissioning grid), the Output's own drawing whatever a Frame's
    # content is; False when nothing was presented.
    def patterned(self, output_id: str) -> bool: ...


class UnavailableRenderer:
    """A part of the drawing path could not be made (player/renderer_root.py), and nothing else: a
    Player with no screen connected has its renderer. Registration remains possible without falsely
    acknowledging native output."""

    gl_renderer = None  # no GL context: nothing to report
    can_draw = False    # every Frame it is given stays black (player/frame_black.py)

    def set_node(self, serial: str | None) -> None:
        pass

    def set_room_lights(self, document: RoomLightsDocument) -> None:
        pass

    def prepare(self, layer: LocalLayer, binding: OutputBinding) -> PrepareResult:
        return PrepareResult("failed", "capacity")

    def capacity(self, compositions: tuple[OutputComposition, ...]) -> CapacityResult:
        return CapacityResult(False)

    def present(self, composition: OutputComposition) -> PresentationResult:
        return PresentationResult("failed", "capacity")

    def release(self, assignment_id: str) -> None:
        pass

    def drawn_grant(self, output_id: str) -> str | None:
        return None

    def drawn_aspect(self, output_id: str) -> float | None:
        return None

    def patterned(self, output_id: str) -> bool:
        return False


class RecordingRenderer:
    """Deterministic simulator. Its default four-slot profile is not Pi evidence.

    ``pending`` and ``prepare_failures`` are controlled before preroll;
    ``presentation_failures`` exercises failure after successful preparation. A
    failed/pending presentation never replaces ``outputs``' successful composition.
    Capacity counts, as a stand-in for the plane renderer's controller budget, every resident picture
    (current, replacement, overlay, retained, on any Output) plus the compositions asked
    about; a released picture frees its slot even while ``outputs`` still records it.
    """

    def __init__(self, capacity: int = 4, screen: OutputSize = (1920, 1080)):
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 0:
            raise ValueError("capacity must be a nonnegative integer")
        self.limit = capacity
        self.gl_renderer: str | None = None
        self.can_draw = True
        self.pending: set[str] = set()
        self.prepare_failures: set[str] = set()
        self.presentation_failures: set[str] = set()
        self.preparations: list[LocalLayer] = []
        self.presentations: list[OutputComposition] = []
        self.outputs: dict[str, OutputComposition] = {}
        self.resident: dict[str, LocalLayer] = {}
        self.player_id: str | None = None
        self.room_lights: list[RoomLightsDocument] = []     # every document drawn with, in order
        # Each Output's grant, given at its first successful present (a test may set another).
        self.grants: dict[str, str] = {}
        self.patterns: set[str] = set()     # the Outputs showing a pattern ground (a test sets it)
        # Every Output's screen as it hangs, and the Frame's shape each last successful present drew
        # (its binding's Position box placed on `screen`, as the plane renderer places it).
        self.screen = screen
        self.aspects: dict[str, float] = {}

    def set_node(self, serial: str | None) -> None:
        self.serial = serial

    def set_room_lights(self, document: RoomLightsDocument) -> None:
        self.room_lights.append(document)

    def prepare(self, layer: LocalLayer, binding: OutputBinding) -> PrepareResult:
        self.preparations.append(layer)
        key = layer.layer.assignment_id
        if key in self.prepare_failures:
            return PrepareResult("failed", "decode")
        if key in self.pending:
            self.resident[key] = layer
            return PrepareResult("pending")
        self.resident[key] = layer
        return PrepareResult("prepared")

    def capacity(self, compositions: tuple[OutputComposition, ...]) -> CapacityResult:
        media = {
            local.layer.assignment_id
            for composition in compositions
            for local in composition.layers
            if local.layer.variant is not None
        }
        media.update(key for key, local in self.resident.items() if local.layer.variant is not None)
        return CapacityResult(len(media) <= self.limit, qualified=False)

    def present(self, composition: OutputComposition) -> PresentationResult:
        keys = {local.layer.assignment_id for local in composition.layers}
        if keys & self.presentation_failures:
            return PresentationResult("failed", "decode")
        if keys & self.pending:
            return PresentationResult("pending")
        self.presentations.append(composition)
        self.outputs[composition.binding.output_id] = composition
        self.grants.setdefault(composition.binding.output_id, str(uuid4()))
        self.aspects[composition.binding.output_id] = place_box(
            composition.binding.calibration.fit.box(), self.screen).aspect
        return PresentationResult("presented")

    def release(self, assignment_id: str) -> None:
        self.resident.pop(assignment_id, None)

    def drawn_grant(self, output_id: str) -> str | None:
        return self.grants.get(output_id)

    def drawn_aspect(self, output_id: str) -> float | None:
        return self.aspects.get(output_id)

    def patterned(self, output_id: str) -> bool:
        return output_id in self.patterns
