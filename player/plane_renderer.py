"""The Player's renderer (player/rendering.py `Renderer`): each layer's picture finished once at its
finish size (player/planes.py `finish_size`), shown as a plane the display controller places and fades (render redesign, run ledgers
.claude/runs/render-planes/s1-page.md and s3-page.md), the Player's only renderer.

The composition root of the new path: it composes and calls, it never computes a rule. Each rule
has its home: what can be seen (player/visibility.py), a layer's alpha at a frame time, when a
fade under way ends and the moments a composition's seen layers change (player/look.py), the planes
and their strengths (player/planes.py), the controller's limits (player/controller_budget.py),
pixels (contracts/frame_fit.py `place`), the picture (player/fit_pass.py), a pattern
(player/pattern_pass.py), the screen, a trial and its overlay's corners (player/plane_screen.py),
a calibration target's QR (player/calibration_target.py `target_modules`) and board
(player/geometry.py `picture_board`), one commit in flight (player/pacing.py `FramePacer.free`).

Rules this module owns (one home each):
- **The drawn Position**: the Output's Position trial (`Screens.trial` under the composition's
  grant; a prepare asks under the grant of its binding alone) while one is drawn, else the binding's
  calibration; its box is placed by `place_box` (a box always lies on its screen, so a placement
  never fails). The drawn lighting is the trial's while one is
  drawn, else the binding's. Every presented answer names the drawn Position (`applied_calibration`,
  with the trial's identity while one is drawn), and a commit under a trial carries the trial
  overlay's corners of the drawn placement and the trial's tag (player/plane_screen.py
  `commit_tag`), with photos or with nothing to play (the commissioning grid).
- **When a pattern shows** (s3-page decision 2): while the Output's picture operations carry a test
  pattern, or a trial is drawn over a fallback with no layers (Position's commissioning grid), the
  commit has no planes and its ground is the pattern's: one target per Output, drawn again exactly
  when its request changes (the LUTs' generation counted, as a still's key), fenced, and "pending"
  (the screen keeps its last commit) until finished. A calibration target's QR names the Node's
  serial (`set_node`). The composition reported and tagged stays the looked one: a
  pattern is a tuning overlay, not a change of what plays.
- **One picture per drawn identity**: a picture is decoded, uploaded and finished once for every
  layer that draws it (player/planes.py `drawn_identity`), whatever its assignment; `release` of
  the last layer drawing it frees it. A plane's key is that identity, so a new slot, layer or plan
  of the same photo draws the very picture already shown and "Nothing changed" commits no new one.
- **Seams**: each present looks its composition (player/look.py `look`, the seam rule) from the
  composition alone (what the Frame shows, draws next and keeps, as the executor made it), so the
  next layer of the picture shown does not fade in over it, nor the picture shown fade out to it:
  the only decision of whether a Frame's picture changes, whichever path of the executor brought
  the layer, and the executor reads what is seen through the same look. The one exception is the
  candidate's commit (`_candidate`, while the shell has not admitted the Frame's grant): the screen
  is not the Frame's to draw, so it shows its ground, and the picture returns when the grant is
  admitted, at its look then (a playing layer at full, as before any seam).
- **When a still is decoded**: in `finish`, never in `prepare` or `present`, and at most one still
  decode in flight over every Output (the next starts once it answers, its layer is released, its
  start is refused, or its layer no longer needs it; one answering while its layer waits for a
  fade is taken then: `_settle_decoding`). A still's decode hands
  the GPU only its crop window at its finish size (player/planes.py `still_region`), so its
  texture is at most the finish size, never the whole copy. A new crop window or a new finish
  size (a new crop, a Position whose box changes shape, or size below the source) decodes it
  again and deletes its old texture; the turn, the picture operations, the lights and the LUT
  only draw it again from the texture it has.
- **The room's light never holds up a picture** (`_showable`; owner, 2026-12-30: "Reacting to
  lighting changes shouldn't hold up frame rendering"): a picture finished under the room's light as
  it was a moment ago is still shown, and still counts as prepared, until `finish` has one for the
  light as it is now, which the next commit shows. Everything else a picture depends on is
  something a person set and is told of when it shows, so a present waits for that picture. A
  playing video takes a new light with its next frame, never by drawing the frame it shows again.
- **When a picture is finished again**: a still when anything its pixels depend on changes (its
  decode, its finish size (player/planes.py `finish_size`: the smaller of its cropped source and
  the placement, which the display controller enlarges to the placement), the turn, the crop,
  the placement's aspect, the Output's picture operations, the Frame's lights, its LUT's
  generation); a playing video on each new decoded frame while it is seen (in its screen's last
  commit), into the first of its VIDEO_TARGETS targets the screen has released. Never a fade: a
  fade is a strength.
- **A video's targets are made together**: all VIDEO_TARGETS, at its finish size, by the `finish`
  that draws its first frame (during its prepare lead), never one by one on its first frames
  during the fade that reveals it (Pi diagnosis, milestone 3: ~10 ms of CPU and an import each).
- **Finishing is off the present path** (s3-page decision 4): `present`, `frame` and `prepare` never
  draw, upload, import or fence; they commit and report only pictures the GPU has finished (a fence
  signalled, player/gpu.py: asked, never waited for), so no GPU work sits between a due commit and
  the screen, and a video's newer frame meanwhile leaves its last finished one on screen. A video's
  decoder callback only records its newest frame. `finish`, run after the turn's commits, does the
  work owed, in this order: each seen started video's newest waiting frame (or a prepared video's
  first) drawn into a released target and fenced, one draw per video per call; every pattern ground
  and black picture owed, drawn and fenced; at most one still step over every Output (its decode
  started, its decode taken, a band of BAND_BYTES of its rows uploaded, or its draw) once STEP_GAP
  has passed since the last, seen layers first, then by start. A still not needed before a fade under way on any Output
  is over (it starts after that fade ends) takes no step during it.
- **Every fence is asked**: `finish` ends by asking every outstanding fence (each black picture's,
  each pattern ground's, each layer's draw), so none waits for a present to ask for its picture
  again; a failed layer's draw is given up at once (a still's retired, a video's target and frame
  given back). While a fence is pending and nothing else is owed, `due` is FENCE_POLL away, never
  now: a turn never spins at FRAME priority over the planning tick. A present whose screen's last
  commit is unanswered answers at once, before any sweep, grant or setting work (the last answer
  if it was made for this request, else "pending": Outcomes),
  and `due` reads each such screen's word before judging it overdue, so a turn polling a fence
  costs a read, not a present (Pi diagnosis, milestone 3: the main thread at 87 % while a video's
  fence was pending). The frame loop polls with `waiting`, which asks the fences alone: a turn is
  taken once one signalled, at the next time something else is due, and after an event or a call
  that may have left something owed (`prepare`, `present`, `release`, a setting, a video's frame).
- **The held composition**: each Output's newest composition given to `present` is held, and `frame`
  presents it again at each frame time (a fade's strengths, a newly finished picture, a trial's edit
  reach the screen with no planning tick) until all its layers are released or the renderer closes.
- **The screen's ground**: every commit shows, beneath its planes, the Output's black picture laid
  out for the whole screen (the one black picture of that size, shared with black layers; a Frame's
  dark plane, player/planes.py, shows the black picture of its placement's size), so
  the display controller can always scan out what the planes leave uncovered and the compositor
  never needs its renderer for the screen's black. An Output keeps black pictures of two sizes at
  most, its present's ground and its Frame's placement: a present retires the others (freed once
  no commit shows them), so a trial's edits or a new mode never pile up black targets.
- **A video starts when it is first presented**: prepared, it is ready to start, its first frame
  finished once (later frames wait in the decoder); its first present plays it from the layer's
  position, and from then on each new frame is finished while it is seen.
- **A video that ends early** (decision 0054, contracts/models.py `Layer.ends_early`): seen to its end
  while its layer lasts, it is played again from its start ("loop"), or its first frame is taken and
  the rest wait in the decoder ("show_first"), its last frame staying on screen until the new one is
  finished; "hold_last" asks nothing. No event says a decode has ended, so `due` asks from the time
  it should (END_POLL).
- **Readiness**: a layer is prepared once its picture is finished for the Frame as it is now; a
  covered layer keeps its picture while it may be revealed within the executor's lead.
- **Nothing changed**: a present commits only when the screen would show something else: a
  plane's picture (a still finished again, a video's new frame), its placement or strength, the
  ground, the screen, the tag, the picture change, the grant, the trial's overlay or the drawn
  Position. A layer's play position alone
  changes nothing (a still's picture does not move with it; a video's frame is its decoder's).
- **Nothing to work out again** (`_Settled`): a present that leaves the screen showing the composition
  keeps what it read, and until one of those things changes the next `frame` or `present` of the same
  composition answers from it, composing nothing; a newly finished picture (a video's next
  frame) takes its place in the same commit (`_next_pictures`). Read each time: the grant, the trial, the screen, the
  picture operations, the LUTs' generation and each seen picture's finish; by time, player/look.py
  `still_span`. What changes the renderer's own state (the room's lights, the Node, a release, a
  prepare for another setting) ends it (`_unsettle`). Never kept: a fade under way, a video that
  ends early, a ground not finished, and any other answer than "presented".
- **Commits draw nothing**: every picture is finished before its commit, so a commit is made as
  soon as the last is answered (the pacer's one-in-flight rule, never its cadence slot).
- **The budget at a composition's busiest** (`capacity`, s3-page decision 3): each composition is
  composed at every player/look.py `moments` from now and judged with the other Outputs' by
  `fits`; who gives up a layer is the executor's (player/visibility.py `shed`), never this module's.
  The last yes is kept (`_Fitted`) until what it was judged by changes, a layer or a fade starts or
  ends, or the show clock goes back; a no, and a yes while a layer fades, are worked out each time.
- **Outcomes**: no grant: "pending", nothing committed; a candidate grant: the screen's ground
  under the candidate tag, made again on every present the pacer allows (the shell completes a
  handoff only on a presented commit after its release, which the app cannot see); an Output gone,
  a trial refused or a picture refused: "failed"
  ("decode"); over the controller budget with every other Output's last commit: "failed"
  ("capacity"), nothing committed; a seen layer's picture (or the pattern) not finished yet:
  "pending", the screen keeps its last commit; else "presented" (that commit), its composition the
  looked one. A "presented" answers only the request asked (player/rendering.py
  `OutputComposition.request`; the frame loop and the planning tick share the one commit in flight):
  while the screen's last commit is unanswered, the last answer if it was made for this request,
  else "pending"; a present that shows what the last commit shows answers with this request's look.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable, Hashable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from itertools import product
from pathlib import Path
from typing import Final, Literal, Protocol

from contracts.calibration_target import QrModules, TargetCode
from contracts.frame_fit import Placement, place_box
from contracts.frame_lighting import FrameLighting
from contracts.models import (
    AppliedCalibration,
    Calibration,
    Layer,
    OutputBinding,
    PhotoCrop,
    frame_size_mm,
)
from contracts.node_frame import PictureOperations, neutral_operations
from contracts.node_picture import UPGRADE_DISPLAY_LIGHT
from contracts.photo_crop import CENTRED
from contracts.room_light import RoomLightsDocument
from contracts.tuning import TARGET_PATTERNS
from player.calibration_target import target_modules
from player.calibration_trial import AppliedTrial
from player.controller_budget import PI5, ControllerBudget, fits
from player.decode import StillPicture, StillRegion
from player.fit_pass import DrawTarget, FitRequest, FitSource, target_size
from player.geometry import FrameLights, picture_board, picture_lights
from player.gpu import DmabufFrame, Target
from player.look import fade_end, look, moments, next_change, still_span
from player.luts import LutSource
from player.pacing import DEFAULT_REFRESH, TOLERANCE, FramePacer, Word
from player.pattern_pass import PatternRequest
from player.plane_screen import (
    FrameGrant,
    OverlayCorners,
    PresentRefused,
    ScreenPicture,
    commit_tag,
    overlay_corners,
)
from player.planes import (
    Composition,
    FrameLayers,
    Plane,
    Screen,
    compose,
    drawn_identity,
    finish_size,
    still_region,
)
from player.rendering import (
    CapacityResult,
    LocalLayer,
    OutputComposition,
    PrepareResult,
    PresentationResult,
)
from player.visibility import visible_now

VIDEO_TARGETS: Final = 3        # a playing video's targets: one shown, one in flight, one drawn
STEP_GAP: Final = DEFAULT_REFRESH
"""Seconds between two finishing steps of stills, over every Output (module rule): one a refresh."""
FENCE_POLL: Final = 0.001
"""Seconds between two asks of a pending fence while nothing else is owed (module rule, Every fence
is asked): the frame loop sleeps between them, so the planning tick and the decoders' callbacks run,
and takes a turn only once one has signalled (`waiting`)."""
END_POLL: Final = 0.02
"""Seconds between two asks of a video that should have ended by now (module rule, ends early)."""
BAND_BYTES: Final = 4 << 20
"""The bytes of a still's rows one upload step copies (a 4K picture's 33 MB in eight steps)."""


class Screens(Protocol):
    """player/plane_screen.py `PlaneScreens`, as this module uses it."""

    def screen(self, output_id: str) -> Screen | None: ...

    def grant(self, composition: OutputComposition) -> FrameGrant | None: ...

    def picture(self, output_id: str) -> PictureOperations | None: ...

    def trial(self, composition: OutputComposition, grant: FrameGrant) -> AppliedTrial | None: ...

    def import_picture(self, target: Target) -> ScreenPicture | None: ...

    def busy(self, picture: ScreenPicture) -> bool: ...

    def forget(self, picture: ScreenPicture) -> None: ...

    def present(self, composition: Composition, pictures: Mapping[Hashable, ScreenPicture], grant: FrameGrant,
                tag: str, picture_change: int | None, ground: ScreenPicture | None = None,
                overlay: OverlayCorners | None = None) -> int | PresentRefused: ...

    def presentation(self, output_id: str, now: float) -> Word | None: ...


class Device(Protocol):
    """player/gpu.py `Gpu`, as this module uses it."""

    def target(self, size: tuple[int, int], *, opaque: bool) -> Target: ...

    def free(self, target: Target) -> None: ...

    def texture(self, size: tuple[int, int]) -> int: ...

    def upload(self, texture: int, size: tuple[int, int], stride: int, pixels: bytes,
               rows: tuple[int, int]) -> None: ...

    def delete_texture(self, texture: int) -> None: ...

    def import_frame(self, frame: DmabufFrame) -> int: ...

    def forget_frames(self, fds: tuple[int, ...]) -> None: ...

    def fence(self) -> int: ...

    def signalled(self, fence: int) -> bool: ...

    def forget_fence(self, fence: int) -> None: ...


class Fitter(Protocol):
    """player/fit_pass.py `FitPass`, as this module uses it."""

    def draw(self, request: FitRequest, target: DrawTarget) -> None: ...

    def black(self, target: DrawTarget) -> None: ...


class Patterns(Protocol):
    """player/pattern_pass.py `PatternPass`, as this module uses it."""

    def draw(self, request: PatternRequest, target: DrawTarget) -> None: ...


class Still(Protocol):
    """player/decode.py `StillDecode`, as this module uses it."""

    def result(self) -> StillPicture | Literal["pending", "failed"]: ...

    def close(self) -> None: ...


class Video(Protocol):
    """player/decode.py `VideoFrames`, as this module uses it."""

    def seek(self, position: float) -> bool: ...

    def latest(self) -> DmabufFrame | None: ...

    def done(self, frame: DmabufFrame) -> None: ...

    def buffers(self) -> tuple[int, ...]: ...

    @property
    def ended(self) -> bool: ...

    def close(self) -> None: ...


StillFactory = Callable[[Path, StillRegion], Still]
VideoFactory = Callable[[Path, Callable[[], None]], Video]


_PENDING: Final = PresentationResult("pending")
_FAILED: Final = PresentationResult("failed", "decode")


def _answers(result: PresentationResult, composition: OutputComposition) -> bool:
    """Whether `result` is an answer about `composition`: one made for its request
    (player/rendering.py `OutputComposition.request`; module rule, Outcomes)."""
    return result.composition is not None and result.composition.request == composition.request


def _expiry(trial: AppliedTrial, now: float) -> float:
    """When a drawn Position trial runs out, on the renderer's clock (`now` read from it): its expiry
    is on CLOCK_BOOTTIME (player/plane_screen.py), read against it here at once."""
    boottime = getattr(time, "CLOCK_BOOTTIME", None)
    clock_now = time.monotonic() if boottime is None else time.clock_gettime(boottime)
    return now + trial.candidate.expires_boottime_ms / 1000 - clock_now


@dataclass
class _Picture:
    """One target the fit pass drew into, the compositor's buffer of it, and the GPU's fence after
    the draw (0 once it has signalled: the picture is finished)."""
    target: Target
    shown: ScreenPicture
    fence: int = 0


@dataclass(frozen=True)
class _Drawn:
    """The Position a Frame is drawn with now (module rule): the trial's while one is drawn, else
    the binding's calibration and lighting."""
    calibration: Calibration
    lighting: FrameLighting
    trial: AppliedTrial | None

    @property
    def applied(self) -> AppliedCalibration:
        """What a presented answer reports: the drawn calibration, with the trial's identity."""
        if self.trial is None:
            return AppliedCalibration(calibration=self.calibration)
        candidate = self.trial.candidate
        return AppliedCalibration(calibration=self.calibration, trial_id=str(candidate.trial_id),
                                  trial_generation=candidate.generation, trial_sequence=candidate.sequence,
                                  candidate_sha256=candidate.candidate_sha256)


@dataclass(frozen=True)
class _Setting:
    """What a Frame's pictures are finished for now: the Position drawn, its screen, its placement
    on it (whose `aspect` is the Frame's shape), the picture operations drawn and the change a tag names (None:
    the stand-in, never tagged), the Frame's lights, its LUT and the LUTs' generation."""
    drawn: _Drawn
    screen: Screen
    placement: Placement
    operations: PictureOperations
    tagged: int | None
    lights: FrameLights
    lut: bytes | None
    generation: int

    @property
    def size(self) -> tuple[int, int]:
        """A black layer's picture as it is laid out on the screen: the whole placement's target
        (player/fit_pass.py)."""
        return target_size((self.placement.width, self.placement.height), self.screen.turn)

    def finish(self, layer: Layer) -> tuple[int, int]:
        """`layer`'s finish size as it hangs (player/planes.py `finish_size` at this placement)."""
        return finish_size(layer, self.placement)

    def target(self, layer: Layer) -> tuple[int, int]:
        """`layer`'s picture as it is laid out on the screen: its finish size's target."""
        return target_size(self.finish(layer), self.screen.turn)

    @property
    def ground(self) -> tuple[int, int]:
        """The screen's ground as it is laid out: the whole screen's target."""
        return target_size(self.screen.size, self.screen.turn)


@dataclass
class _Layer:
    """One media layer's decode and its finished pictures. A still: its decode of `region` (none
    until `finish` starts it), its source taken from the decode, uploaded into `texture` a band at
    a time (`uploaded` rows so far), then one picture, finished again when its key changes. A video: up to VIDEO_TARGETS pictures, the newest decoded
    frame drawn into the first the screen has released. `picture` is the newest finished picture
    and `key` what it was finished for; `drawing` a picture drawn whose fence has not signalled,
    for `drawing_key` (a video's, of the frame `drawing_frame`); `held` is a video's frame in
    `picture` (kept, so a new key draws it again), `waiting` a newer one not drawn yet, `started`
    whether a present has played it. `serial` counts the pictures finished (module rule, Nothing
    changed); `want` is the setting the last prepare or present asked it for, which `finish`
    finishes it for."""
    local: LocalLayer
    binding: OutputBinding
    still: Still | None = None
    region: StillRegion | None = None
    video: Video | None = None
    source: StillPicture | None = None
    texture: int = 0
    uploaded: int = 0
    picture: _Picture | None = None
    key: tuple | None = None
    drawing: _Picture | None = None
    drawing_key: tuple | None = None
    drawing_frame: DmabufFrame | None = None
    targets: list[_Picture] = field(default_factory=list)
    held: DmabufFrame | None = None
    waiting: DmabufFrame | None = None
    started: bool = False
    serial: int = 0
    failed: bool = False
    want: _Setting | None = None
    # A video that ends early (module rule): when its decode should end (monotonic; None: nothing
    # follows its end), and its first frame alone, asked for or taken.
    ends_at: float | None = None
    first: Literal["owed", "taken"] | None = None


@dataclass(frozen=True)
class _Settled:
    """What a present read when the screen shows its composition (module rule, Nothing to work out
    again): the composition, the stretch of plan time it looks the same in (player/look.py
    `still_span`), its `next_change` on the renderer's clock, the grant and the setting it was drawn
    under (each of them can change without a call that presents), and what the commit was made of."""
    composition: OutputComposition
    span: tuple[float, float]
    change: float | None
    grant: FrameGrant
    setting: _Setting
    composed: Composition
    tag: str
    overlay: OverlayCorners | None
    ground: ScreenPicture
    pictures: Mapping[Hashable, ScreenPicture]
    serials: tuple[tuple[_Layer, int], ...]     # each seen picture's layer and the finish of it shown

    def looks(self, composition: OutputComposition, at: float) -> bool:
        """Whether `composition`, one that is the `same`, looks at `at` as it did when settled."""
        since, until = self.span
        return composition.timebase is None or since <= at + composition.timebase < until

    def same(self, composition: OutputComposition) -> bool:
        """Whether `composition` asks for what was settled, whatever its show clock."""
        mine = self.composition
        if composition is mine:
            return True
        if composition.timebase is None or mine.timebase is None:
            return composition == mine
        return (composition.request == mine.request and composition.following == mine.following
                and composition.shown == mine.shown)


@dataclass(frozen=True)
class _Asked:
    """One Output's composition `capacity` is asked about, and what its planes are laid out by."""
    composition: OutputComposition
    drawn: _Drawn
    screen: Screen
    patterned: bool


@dataclass(frozen=True)
class _Fitted:
    """One Output's part of a `capacity` that answered yes, which stands for the plan times in [since,
    until): until then it looks as it did (player/look.py `still_span`), and the `moments` still to come
    were all judged."""
    asked: _Asked
    since: float
    until: float

    def fits(self, asked: _Asked, at: float) -> bool:
        """Whether that yes answers `asked` at `at`."""
        mine, new = self.asked.composition, asked.composition
        if (asked.screen != self.asked.screen or asked.patterned is not self.asked.patterned
                or asked.drawn != self.asked.drawn or new.request != mine.request):
            return False
        if new.timebase is None or mine.timebase is None:
            return new.timebase is mine.timebase and [each.alpha for each in new.layers] == [
                each.alpha for each in mine.layers]
        return (self.since <= at + new.timebase < self.until
                and new.following == mine.following and new.shown == mine.shown)


@dataclass
class _Output:
    """One screen's commits: its pacer, the last answer, the pictures and the layers its last
    commit shows, and what that commit showed (module rule, Nothing changed); when its last commit
    was made, when the trial drawn by the last present runs out (on the renderer's clock), and the
    grant its last presented commit was drawn under and the Frame's shape it drew."""
    pacer: FramePacer = field(default_factory=FramePacer)
    last: PresentationResult = _PENDING
    shown: frozenset[int] = frozenset()
    seen: frozenset[str] = frozenset()
    committed: tuple | None = None
    patterned: bool = False                     # the last presented commit drew a pattern ground
    submitted: float = -float("inf")
    expires: float | None = None
    grant: str | None = None                # the admitted grant of its last presented commit
    aspect: float | None = None             # the Frame's shape its last presented commit was drawn at
    settled: _Settled | None = None         # what the last present read, while it need not be read again


class PlaneRenderer:
    """The new path's renderer (module rules). Every method on one owning thread (the Player's GLib
    main loop), the thread the Gpu's context is current on. The VideoFactory hands each video's
    `on_frame` to that thread (player/decode.py calls it on a streaming thread). The frame loop
    (player/mainloop.py `FrameLoop`) calls `frame`, then `finish`, on each turn, and turns again at
    `due`: a picture becomes showable when the GPU finishes it, which no event announces."""

    def __init__(self, screens: Screens, device: Device, fitter: Fitter, patterns: Patterns, luts: LutSource, *,
                 stills: StillFactory, videos: VideoFactory, budget: ControllerBudget = PI5,
                 clock: Callable[[], float] = time.monotonic, gl_renderer: str | None = None) -> None:
        """`gl_renderer`: the Gpu context's GL_RENDERER (player/rendering.py `Renderer`)."""
        self._screens, self._device, self._fitter, self._patterns, self._luts = (
            screens, device, fitter, patterns, luts)
        self._stills, self._videos, self._budget, self._clock = stills, videos, budget, clock
        self.gl_renderer = gl_renderer
        self.can_draw = True        # made: its screens, GPU and passes are up (player/renderer_root.py)
        self._room_lights: RoomLightsDocument | None = None
        self._serial: str | None = None
        self._qr: tuple[TargetCode, QrModules] | None = None       # the newest QR made, by its code
        # Output -> its pattern ground: the request it was drawn for, its picture (None: refused).
        self._grounds: dict[str, tuple[tuple, _Picture | None]] = {}
        self._layers: dict[Hashable, _Layer] = {}     # by player/planes.py `drawn_identity`
        self._holders: dict[str, Hashable] = {}     # assignment id -> the picture it draws
        self._blacks: dict[tuple[str, tuple[int, int]], _Picture] = {}
        self._owed_grounds: dict[str, tuple[tuple, PatternRequest, tuple[int, int]]] = {}  # for `finish`
        self._owed_blacks: set[tuple[str, tuple[int, int]]] = set()                     # for `finish`
        self._refused_blacks: set[tuple[str, tuple[int, int]]] = set()  # answered "failed" once, then owed
        self._retired: list[_Picture] = []          # freed once no commit shows them
        self._held: dict[str, OutputComposition] = {}   # Output -> its held composition (module rule)
        self._outputs: dict[str, _Output] = {}
        self._newest: dict[str, Composition] = {}   # every Output's newest composition, for the budget
        self._fitted: dict[bool, tuple[_Fitted, ...]] = {}  # the last `capacity` that fitted: drawn over time, or not
        self._fades: dict[str, tuple[float, float]] = {}    # Output -> its fade's end (plan, monotonic)
        self._stepped = -float("inf")               # when the last finishing step was taken
        self._decoding: _Layer | None = None        # the one still decode in flight (module rule)
        # While the last `due` waited for a fence and nothing was asked of the renderer since: when the
        # next thing but that fence is due (`waiting`). None: a turn has more to look at.
        self._only_fences_until: float | None = None
        self._finished_since_frame = False      # `finish` saw a fence signal: the next `frame` shows it

    @property
    def finishing(self) -> bool:
        """Whether a picture is drawn and not finished yet (its fence pending, or not yet taken up),
        a still is part way through its steps, or a ground is owed (module rule, Finishing is off
        the present path)."""
        return (self._drawn_pending()
                or any(entry.source is not None and entry.picture is None for entry in self._layers.values()))

    def _drawn_pending(self) -> bool:
        """A ground owed to `finish`, or a fence still unsignalled (a layer's draw, a black
        picture's, a pattern ground's): `finish` asks every one (module rule, Every fence is asked)."""
        return self._owed() or self._fenced()

    def _owed(self) -> bool:
        """A pattern ground or a black picture owed to `finish`."""
        return bool(self._owed_blacks or self._owed_grounds)

    def _fenced(self) -> bool:
        """Whether a drawn picture is not taken up yet (`_drawn_pictures`)."""
        return next(self._drawn_pictures(), None) is not None

    def _drawn_pictures(self) -> Iterator[_Picture]:
        """Every picture drawn and not taken up yet: a layer's draw (until a turn takes it, its fence
        signalled or not), a black picture or a pattern ground whose fence `finish` has not seen signal."""
        yield from (entry.drawing for entry in self._layers.values() if entry.drawing is not None)
        yield from (picture for picture in self._blacks.values() if picture.fence)
        yield from (picture for _, picture in self._grounds.values() if picture is not None and picture.fence)

    def set_room_lights(self, document: RoomLightsDocument) -> None:
        """Every Frame's lights from now on; its pictures are finished again (module rule)."""
        self._only_fences_until = None
        self._room_lights = document
        self._unsettle()

    def set_node(self, serial: str | None) -> None:
        """The Node's serial, which a calibration target's QR names (player/calibration_target.py
        `target_modules` of (serial, Output, picture change)); None (a demo on no Node): no code is
        drawn."""
        self._only_fences_until = None
        self._serial = serial
        self._unsettle()

    def _unsettle(self) -> None:
        """Every Output is worked out again at its next present (module rule, Nothing to work out
        again): called by what changes the renderer's own state behind a screen."""
        for state in self._outputs.values():
            state.settled = None

    def capacity(self, compositions: tuple[OutputComposition, ...]) -> CapacityResult:
        """Whether `compositions` (one per Output) fit the controller budget together at their busiest
        (render redesign S3, bead B4): each composed on its screen by its drawn Position at every
        player/look.py `moments` from now, the busiest per Output by player/controller_budget.py
        `load`, judged by `fits`. An Output whose screen is not there, or whose rectangle does not lie
        on it, counts nothing (its present answers that). `qualified` stays False (the budget's
        two-port numbers are estimates, plan Q6). Asks nothing of the GPU or the compositor but the
        screens' facts. A yes is kept while nothing it was judged by has changed (`_Fitted`)."""
        now = self._clock()
        asked: list[_Asked] = []
        for composition in compositions:
            try:
                drawn = self._drawn(composition, self._screens.grant(composition))
            except ValueError:
                continue                            # a trial refused: its present answers that
            screen = self._screens.screen(composition.binding.output_id)
            if screen is not None:
                operations = self._screens.picture(composition.binding.output_id)
                asked.append(_Asked(composition, drawn, screen, self._patterned(composition, operations, drawn)))
        kind = any(each.composition.timebase is not None for each in asked)
        known = self._fitted.pop(kind, ())
        if len(known) == len(asked) and all(kept.fits(each, now) for kept, each in zip(known, asked, strict=True)):
            self._fitted[kind] = known
            return CapacityResult(True)
        busiest: list[tuple[Composition, ...]] = []
        for each in asked:
            if each.patterned:
                busiest.append((Composition(each.screen, ()),))     # a pattern is the ground: no planes
                continue
            placement = place_box(each.drawn.calibration.fit.box(), each.screen.size)
            busiest.append(tuple({compose(each.screen, [FrameLayers(
                each.composition.binding.frame_id, placement, look(each.composition, at).layers)])
                for at in moments(each.composition, now)}))
        available = all(fits(self._budget, together) for together in product(*busiest))
        if available:
            judged = []
            for each in asked:
                span = still_span(each.composition, now)
                if span is None:
                    break
                judged.append(_Fitted(each, now + (each.composition.timebase or 0.0), span[1]))
            else:
                self._fitted[kind] = tuple(judged)
        return CapacityResult(available)

    def frame(self) -> None:
        """Present again every Output's held composition (the newest `present` was given) at this
        frame time, so a fade's strengths, a finished picture or a trial's edit reach the screen with
        no planning tick (render redesign S3, bead B5). Commits only what changed, as `present`;
        never draws. Its answers are the renderer's own: the executor hears at its next present."""
        for composition in list(self._held.values()):
            self._present(composition)

    def finish(self) -> None:
        """The GPU work owed, after this turn's commits (module rule, Finishing is off the present
        path): each seen started video's newest waiting frame drawn into a released target and
        fenced; every pattern ground and black picture owed, drawn and fenced; at most one still step
        over every Output (STEP_GAP). Never commits and never waits for a fence."""
        self._finished_since_frame = False      # what signalled before was there for `frame` to show
        for drawn, entry in list(self._layers.items()):
            if entry.failed or entry.want is None:
                continue
            if entry.video is not None:
                self._draw_video(drawn, entry)
            elif entry.drawing is not None:
                self._still_ready(entry, entry.want)    # a finished draw taken up: nothing more owed
        for output_id, (key, request, size) in list(self._owed_grounds.items()):
            try:
                picture = self._draw(lambda target, request=request: self._patterns.draw(request, target), size,
                                     opaque=True)
            except (RuntimeError, ValueError):      # FitFailed, a Gpu or compositor refusal
                picture = None
            self._grounds[output_id] = (key, picture)
        self._owed_grounds.clear()
        for owed in sorted(self._owed_blacks):
            try:
                self._blacks[owed] = self._draw(self._fitter.black, owed[1], opaque=True)
            except (RuntimeError, ValueError):
                self._refused_blacks.add(owed)
        self._owed_blacks.clear()
        self._settle_decoding()
        if self._may_step():
            for entry in self._owed_stills():
                if self._still_step(entry):
                    break
        self._ask_fences()

    def _ask_fences(self) -> None:
        """Ask every outstanding fence (module rule, Every fence is asked); a failed layer's draw is
        given up."""
        for entry in self._layers.values():
            if entry.failed and entry.drawing is not None:
                self._give_up_drawing(entry)
        for picture in list(self._drawn_pictures()):
            self._finished(picture)

    def _give_up_drawing(self, entry: _Layer) -> None:
        """A failed layer's draw, never taken up: a still's picture retired, a video's target kept
        among its targets with its fence forgotten and its frame given back to the decoder."""
        drawing, entry.drawing = entry.drawing, None
        if entry.video is None:
            self._retired.append(drawing)
            return
        if drawing.fence:
            self._device.forget_fence(drawing.fence)
            drawing.fence = 0
        frame, entry.drawing_frame = entry.drawing_frame, None
        if frame is not None and frame is not entry.held and frame is not entry.waiting:
            entry.video.done(frame)

    def due(self) -> float | None:
        """When `frame` and `finish` are next owed with no event to announce it (monotonic seconds;
        render redesign S3, bead B5): now while a ground is owed, a video frame waits to be drawn
        into a free target, or `finish` saw a picture finished that no `frame` has shown yet; FENCE_POLL from now while a fence is pending (module rule, Every fence
        is asked); the time the
        next still step may be taken while a still is owed one (after the fade it waits for, module
        rule); the soonest player/look.py `next_change` of a held composition (a trial's expiry
        included), though a change owed while that screen's last commit is unanswered is announced
        by the answer (the compositor speaks: the frame loop's read), so it is due only once that
        commit is overdue (its word read first: an answer read since the turn frees it now); None
        when nothing changes until an event."""
        now = self._clock()
        self._only_fences_until = None
        if self._finished_since_frame or self._owed() or any(self._video_owed(drawn, entry) for drawn, entry in self._layers.items()):
            return now
        times = [max(now, self._stepped + STEP_GAP * (1 - TOLERANCE), self._deferred_until(entry.local))
                 for entry in self._owed_stills()]
        times += [max(now + END_POLL, entry.ends_at) for drawn, entry in self._layers.items()
                  if entry.ends_at is not None and not entry.failed and self._seen(drawn)]
        for output_id, composition in self._held.items():
            state = self._outputs.get(output_id)
            expires = None if state is None else state.expires
            settled = None if state is None else state.settled
            if settled is not None and settled.composition is composition and settled.looks(composition, now):
                change = min((at for at in (settled.change, expires) if at is not None), default=None)
            else:
                change = next_change(composition, now, expires)
            if change is None:
                continue
            if state is not None and state.pacer.in_flight:
                word = self._screens.presentation(output_id, now)      # an answer read since the turn
                if word is not None:
                    state.pacer.answered(word)
            if state is not None and state.pacer.in_flight:
                change = max(change, state.submitted + state.pacer.overdue)
            times.append(max(now, change))
        if self._fenced():
            self._only_fences_until = min(times, default=math.inf)
            times.append(now + FENCE_POLL)
        return min(times, default=None)

    def waiting(self) -> float | None:
        """At a time `due` named and with no event since: when to ask again while the GPU is still at
        work and nothing else is owed, else None (take the turn: `frame`, `finish`, `due`). It asks the
        fences and composes nothing, so waiting out a draw costs a question a millisecond, not a turn."""
        now = self._clock()
        if self._only_fences_until is None or now >= self._only_fences_until:
            return None
        fences = [picture.fence for picture in self._drawn_pictures()]
        if not fences or any(not fence or self._device.signalled(fence) for fence in fences):
            return None                                 # a picture is finished, or its draw is to be taken up
        return now + FENCE_POLL

    def prepare(self, local: LocalLayer, binding: OutputBinding) -> PrepareResult:
        """Decode `local` and ask `finish` for its picture for `binding`'s Frame as it is drawn now
        (module rules): "prepared" once finished, "pending" while decoding or finishing (or before the
        Output is there, while its trial is refused, or while a fade it is not needed before is
        under way), "failed" ("decode") when its media cannot be decoded or drawn. A black layer is prepared once its black picture
        is finished."""
        self._only_fences_until = None
        setting = self._binding_setting(binding)
        if setting == "gone":
            return PrepareResult("pending")
        entry = self._layers.get(drawn_identity(local.layer))
        if self._deferred(local) and (entry is None or entry.picture is None):
            return PrepareResult("pending")         # a picture already finished costs the fade nothing
        picture = self._ready(local, binding, setting)
        if picture == "failed":
            return PrepareResult("failed", "decode")
        return PrepareResult("pending" if picture == "pending" else "prepared")

    def present(self, composition: OutputComposition) -> PresentationResult:
        """Show `composition` (its layers looked at this frame time, player/look.py) on its Output as
        one commit over the screen's ground (or its pattern ground), by its drawn Position, within
        the controller budget with every other Output's last commit (module rules, Outcomes). While
        the screen's last commit has no word from the compositor (player/pacing.py) nothing is
        committed; a present that shows what the last commit shows commits nothing either (the
        answer in each case: module rule, Outcomes). `composition` is held (module rule) for
        `frame`."""
        self._only_fences_until = None
        self._held[composition.binding.output_id] = composition
        return self._present(composition)

    def _present(self, composition: OutputComposition) -> PresentationResult:
        """`present` of `composition`, not held again."""
        output_id = composition.binding.output_id
        now = self._clock()
        state = self._outputs.setdefault(output_id, _Output())
        word = self._screens.presentation(output_id, now)
        if word is not None:
            state.pacer.answered(word)
        if not state.pacer.free(now):               # nothing can be committed: no other work (module rule)
            return state.last if _answers(state.last, composition) else _PENDING
        self._sweep()
        if self._still_settled(state, composition, now):
            answer = self._next_pictures(state, state.settled, now)
            if answer is not None:
                return answer
        state.settled = None
        grant = self._screens.grant(composition)
        if grant is None:
            return _PENDING
        try:
            setting = self._setting(composition.binding, self._drawn(composition, grant))
        except ValueError:                          # a trial refused
            return _FAILED
        if setting == "gone":
            return _FAILED
        state.expires = None if setting.drawn.trial is None else _expiry(setting.drawn.trial, now)
        self._keep_blacks(output_id, {setting.ground, setting.size})
        ground = self._black(output_id, setting.ground)
        if ground == "failed":
            return _FAILED
        ground = None if ground == "pending" else ground        # the compositor's black meanwhile
        if not grant.admitted or not grant.matches(composition):
            return self._candidate(state, setting.screen, grant, ground, now)
        looked = look(composition, now)
        ending = fade_end(composition, now)
        if ending is None:
            self._fades.pop(output_id, None)
        else:
            self._fades[output_id] = (ending, ending - composition.timebase)
        pattern = self._pattern_request(composition, setting)
        if pattern is None:
            self._forget_pattern(output_id)
            composed = compose(setting.screen, [FrameLayers(composition.binding.frame_id, setting.placement,
                                                            looked.layers)])
        else:
            composed = Composition(setting.screen, ())
        if not fits(self._budget, tuple({**self._newest, output_id: composed}.values())):
            return PresentationResult("failed", "capacity")
        pictures: dict[Hashable, ScreenPicture] = {}
        if pattern is not None:
            ground = self._pattern(output_id, pattern, setting)
            if ground == "failed":
                return _FAILED
            if ground == "pending":
                return _PENDING                     # the screen keeps its last commit
        for plane in composed.planes:
            picture = (self._black(output_id, setting.size) if plane.layer is None
                       else self._ready(plane.layer, composition.binding, setting, live=True,
                                        at=None if composition.timebase is None else now + composition.timebase))
            if picture == "failed":
                return _FAILED
            if picture == "pending":
                return _PENDING                     # the screen keeps its last commit
            pictures[plane.key] = picture
        drawn = setting.drawn
        tag = commit_tag(looked, visible_now(looked.layers), drawn.trial)
        overlay = None if drawn.trial is None else overlay_corners(setting.placement, setting.screen.size)
        answer = self._commit(state, grant, setting, composed, pictures, ground, tag, overlay, looked, now)
        if answer.status == "presented":
            self._newest[output_id] = composed
            state.patterned = pattern is not None
            self._settle(state, composition, setting, grant, composed, pictures, ground, tag, overlay, now)
        return answer

    def _next_pictures(self, state: _Output, settled: _Settled, now: float) -> PresentationResult | None:
        """The settled screen with the pictures its layers finished since (a video's next frame, a still
        drawn again; module rule, Nothing to work out again), in one commit of the same planes, tag and ground; the last
        answer, looked at `now`, when none did. None when one is not there to show: the present works
        everything out."""
        looked = look(settled.composition, now)
        moved = {id(entry) for entry, serial in settled.serials
                 if entry.serial != serial or (entry.drawing is not None and self._finished(entry.drawing))}
        if not moved:
            state.last = replace(state.last, composition=looked)
            return state.last
        pictures = dict(settled.pictures)
        for plane in settled.composed.planes:
            if plane.layer is not None and id(self._layers.get(plane.key)) in moved:
                picture = self._ready(plane.layer, settled.composition.binding, settled.setting, live=True)
                if isinstance(picture, str):
                    return None
                pictures[plane.key] = picture
        answer = self._commit(state, settled.grant, settled.setting, settled.composed, pictures, settled.ground,
                              settled.tag, settled.overlay, looked, now)
        state.settled = None if answer.status != "presented" else replace(settled, pictures=pictures,
            serials=tuple((entry, entry.serial) for entry, _ in settled.serials))
        return answer

    def _commit(self, state: _Output, grant: FrameGrant, setting: _Setting, composed: Composition,
                pictures: Mapping[Hashable, ScreenPicture], ground: ScreenPicture | None, tag: str,
                overlay: OverlayCorners | None, looked: OutputComposition, now: float) -> PresentationResult:
        """One commit of `composed` showing `pictures`, unless the last one shows the very same (module
        rule, Nothing changed); "presented" with `looked`, or "failed" when the screen refuses it."""
        applied = setting.drawn.applied
        shows = (composed.screen, tuple(self._shown(plane, pictures) for plane in composed.planes), tag,
                 setting.tagged, grant.grant_id, None if ground is None else ground.handle, overlay, applied)
        if state.committed == shows and state.last.status == "presented":
            state.last = replace(state.last, composition=looked)
            return state.last                       # what the screen shows is this request's look
        sequence = self._screens.present(composed, pictures, grant, tag, setting.tagged, ground, overlay)
        if not isinstance(sequence, int):
            return _FAILED
        state.pacer.submitted(sequence, now)
        state.submitted = now
        state.shown = frozenset([*(picture.handle for picture in pictures.values()),
                                 *(() if ground is None else (ground.handle,))])
        state.seen = frozenset(pictures)
        state.committed = shows
        state.grant = str(grant.grant_id)
        state.aspect = setting.placement.aspect
        state.last = PresentationResult("presented", composition=looked, presented_at=now,
                                        applied_calibration=applied)
        self._sweep()
        return state.last

    def _settle(self, state: _Output, composition: OutputComposition, setting: _Setting, grant: FrameGrant,
                composed: Composition, pictures: Mapping[Hashable, ScreenPicture], ground: ScreenPicture | None,
                tag: str, overlay: OverlayCorners | None, now: float) -> None:
        """Keep what this present read when nothing but what `_still_settled` asks can change what the
        screen shows (module rule, Nothing to work out again)."""
        entries = [entry for key in pictures if (entry := self._layers.get(key)) is not None]
        span = still_span(composition, now)
        if span is None or ground is None or any(entry.ends_at is not None for entry in entries):
            return
        state.settled = _Settled(
            composition, span, next_change(composition, now), grant, setting, composed, tag, overlay, ground, pictures,
            tuple((entry, entry.serial) for entry in entries))

    def _still_settled(self, state: _Output, composition: OutputComposition, now: float) -> bool:
        """Whether nothing `composition` is drawn from has changed since the present that settled the
        screen (module rule, Nothing to work out again), its pictures' finishes aside. What was settled
        is then `composition`'s."""
        settled = state.settled
        if settled is None or not settled.same(composition) or not settled.looks(composition, now):
            return False
        if composition is not settled.composition:  # the same, made again: `due` asks by identity
            change = (settled.change if composition.timebase == settled.composition.timebase
                      else next_change(composition, now))       # the show clock moved: so does the next fade
            settled = state.settled = replace(settled, composition=composition, change=change)
        if any(entry.failed for entry, _ in settled.serials):
            return False
        setting = settled.setting
        if setting.generation != self._luts.generation():
            return False
        output_id = composition.binding.output_id
        grant = self._screens.grant(composition)
        if (grant != settled.grant or self._screens.screen(output_id) != setting.screen
                or self._screens.picture(output_id) != (None if setting.tagged is None else setting.operations)):
            return False
        try:
            return self._screens.trial(composition, grant) == setting.drawn.trial
        except ValueError:                          # a trial refused: the present answers for it
            return False

    def drawn_grant(self, output_id: str) -> str | None:
        """The grant `output_id`'s last presented commit was drawn under (an admitted grant whose
        binding the composition matches); None before one, and after a candidate's ground."""
        state = self._outputs.get(output_id)
        return None if state is None else state.grant

    def drawn_aspect(self, output_id: str) -> float | None:
        """The Frame's shape (width over height) `output_id`'s last presented commit was drawn at: its
        placement's `aspect` (`_Setting.placement`); None before one, and after a candidate's ground, as
        `drawn_grant`."""
        state = self._outputs.get(output_id)
        return None if state is None else state.aspect

    def patterned(self, output_id: str) -> bool:
        """Whether `output_id`'s last presented commit drew a pattern ground (module rule, When a
        pattern shows); False before one, and after a candidate's ground."""
        state = self._outputs.get(output_id)
        return state is not None and state.patterned

    def release(self, assignment_id: str) -> None:
        """Drop the layer from the held compositions (one with no layer left is no longer held), and
        its picture's decode, targets and compositor buffers once no other layer draws that picture
        (module rule, One picture per drawn identity) and no commit shows them."""
        self._only_fences_until = None
        for output_id, held in list(self._held.items()):
            kept = tuple(local for local in held.layers if local.layer.assignment_id != assignment_id)
            if len(kept) == len(held.layers):
                continue
            if kept:
                self._held[output_id] = replace(held, layers=kept)
            else:
                del self._held[output_id]
        self._unsettle()
        drawn = self._holders.pop(assignment_id, None)
        if drawn is not None and drawn not in self._holders.values():
            self._drop(drawn)

    def _hold(self, local: LocalLayer) -> Hashable:
        """`local`'s picture (player/planes.py `drawn_identity`), held for its assignment from now
        on; the picture it held before, when another, dropped once no other layer draws it."""
        drawn, assignment_id = drawn_identity(local.layer), local.layer.assignment_id
        before = self._holders.get(assignment_id)
        self._holders[assignment_id] = drawn
        if before is not None and before != drawn and before not in self._holders.values():
            self._unsettle()                        # a settled screen may show it
            self._drop(before)
        return drawn

    def _drop(self, drawn: Hashable) -> None:
        """Drop the picture's decode, targets and compositor buffers once no commit shows them."""
        entry = self._layers.pop(drawn, None)
        if entry is None:
            return
        if self._decoding is entry:
            self._decoding = None
        if entry.still is not None:
            entry.still.close()
        if entry.video is not None:
            frames = {id(frame): frame for frame in (entry.held, entry.waiting, entry.drawing_frame)
                      if frame is not None}
            for frame in frames.values():
                entry.video.done(frame)
            self._device.forget_frames(entry.video.buffers())
            entry.video.close()
            self._retired += entry.targets
        else:
            self._retired += [picture for picture in (entry.picture, entry.drawing) if picture is not None]
        if entry.texture:
            self._device.delete_texture(entry.texture)
        self._sweep()

    def close(self) -> None:
        """Release every layer and stop every decode."""
        for assignment_id in list(self._holders):
            self.release(assignment_id)
        for drawn in list(self._layers):
            self._drop(drawn)
        for output_id in list(self._grounds):
            self._forget_pattern(output_id)
        for picture in [*self._retired, *self._blacks.values()]:
            self._free(picture)
        self._retired.clear()
        self._blacks.clear()
        self._owed_blacks.clear()
        self._refused_blacks.clear()
        self._outputs.clear()
        self._newest.clear()
        self._held.clear()

    def _drawn(self, composition: OutputComposition, grant: FrameGrant | None) -> _Drawn:
        """The Position `composition`'s Frame is drawn with now (module rule): the trial
        `Screens.trial` holds under `grant` (none without a grant), else the binding's. ValueError
        when the trial refuses (player/calibration_trial.py `TrialState.apply`)."""
        trial = None if grant is None else self._screens.trial(composition, grant)
        if trial is None:
            return _Drawn(composition.binding.calibration, composition.binding.lighting, None)
        return _Drawn(trial.calibration, trial.lighting, trial)

    def _place(self, binding: OutputBinding, drawn: _Drawn) -> tuple[Screen, Placement] | Literal["gone"]:
        """The Frame's screen and the drawn Position's box on it (`place_box`; its `aspect` is the
        Frame's shape); "gone" without the screen. Never "failed": a box always places."""
        screen = self._screens.screen(binding.output_id)
        if screen is None:
            return "gone"
        return screen, place_box(drawn.calibration.fit.box(), screen.size)

    def _setting(self, binding: OutputBinding, drawn: _Drawn) -> _Setting | Literal["gone"]:
        """What the Frame's pictures are finished for now, drawn by `drawn` (`_place`'s answers
        otherwise)."""
        placed = self._place(binding, drawn)
        if isinstance(placed, str):
            return placed
        screen, placement = placed
        operations = self._screens.picture(binding.output_id)
        shown = operations or neutral_operations(binding.output_id, 1, UPGRADE_DISPLAY_LIGHT)
        size_mm = frame_size_mm(drawn.calibration.fit, binding.display_mm, screen.turn)
        lights = picture_lights(drawn.lighting, self._room_lights, size_mm, shown.light)
        ref = drawn.lighting.paper.profile
        generation = self._luts.generation()        # before the LUT: one held in between is read again
        return _Setting(drawn, screen, placement, shown,
                        None if operations is None else operations.picture_change, lights,
                        None if ref is None else self._luts.lut(ref), generation)

    def _binding_setting(self, binding: OutputBinding) -> _Setting | Literal["gone"]:
        """`_setting` of `binding`'s Frame with the trial read under its binding's grant (module
        rule); "gone" while that trial refuses (a prepare waits for the next tick)."""
        composition = OutputComposition(binding)
        try:
            return self._setting(binding, self._drawn(composition, self._screens.grant(composition)))
        except ValueError:
            return "gone"

    @staticmethod
    def _patterned(composition: OutputComposition, operations: PictureOperations | None, drawn: _Drawn) -> bool:
        """Whether the Output shows a pattern ground (module rule, When a pattern shows)."""
        return ((operations is not None and operations.test_pattern is not None)
                or (drawn.trial is not None and composition.fallback and not composition.layers))

    def _pattern_request(self, composition: OutputComposition, setting: _Setting) -> PatternRequest | None:
        """The pattern ground `composition`'s Output shows now; None when it shows its pictures."""
        if not self._patterned(composition, setting.operations, setting.drawn):
            return None
        board = None
        if setting.operations.test_pattern in TARGET_PATTERNS:
            board = picture_board(setting.placement, self._modules(setting.operations))
        return PatternRequest(setting.screen.size, setting.placement, setting.screen.turn, setting.operations,
                              setting.lights, setting.lut, board)

    def _modules(self, operations: PictureOperations) -> QrModules | None:
        """The QR a calibration target shows for `operations` (module rule): the code naming this
        Node, the Output and the picture change, made once per code; None without a serial."""
        if self._serial is None:
            return None
        code = TargetCode(self._serial, operations.output_id, operations.picture_change)
        if self._qr is None or self._qr[0] != code:
            self._qr = code, target_modules(code)
        return self._qr[1]

    def _pattern(self, output_id: str, request: PatternRequest,
                 setting: _Setting) -> ScreenPicture | Literal["pending", "failed"]:
        """The Output's pattern ground for `request` (module rule): owed to `finish` when the request
        (or the LUTs' generation) changed since the last, "pending" until the GPU finished it;
        "failed" while the pass, the Gpu or the compositor refuses this request."""
        key = (request, setting.generation)
        held = self._grounds.get(output_id)
        if held is None or held[0] != key:
            self._forget_pattern(output_id)
            self._owed_grounds[output_id] = (key, request, setting.ground)
            return "pending"
        picture = held[1]
        if picture is None:
            return "failed"
        return picture.shown if self._finished(picture) else "pending"

    def _forget_pattern(self, output_id: str) -> None:
        """Retire the Output's pattern ground (freed once no commit shows it); none is owed."""
        self._owed_grounds.pop(output_id, None)
        held = self._grounds.pop(output_id, None)
        if held is not None and held[1] is not None:
            self._retired.append(held[1])

    def _deferred(self, local: LocalLayer) -> bool:
        """Whether `local` is a still not needed before a fade under way on some Output is over: it
        starts after that fade ends (module rule, Finishing is off the present path)."""
        return self._deferred_until(local) > self._clock()

    def _deferred_until(self, local: LocalLayer) -> float:
        """When the last fade `local` waits for (`_deferred`) is over; -inf when it waits for none."""
        variant = local.layer.variant
        if local.layer.presentation != "media" or variant is None or variant.duration is not None:
            return -float("inf")
        now = self._clock()
        return max((until for ends, until in self._fades.values() if until > now and local.layer.start > ends),
                   default=-float("inf"))

    def _shown(self, plane: Plane, pictures: Mapping[Hashable, ScreenPicture]) -> tuple:
        """What `plane` shows (module rule, Nothing changed): its Frame and layer, its picture and
        that picture's finish, its placement and strength; never the layer's play position."""
        entry = None if plane.layer is None else self._layers.get(plane.key)
        return (plane.frame_id, plane.key, pictures[plane.key].handle, 0 if entry is None else entry.serial,
                plane.at, plane.strength)

    def _candidate(self, state: _Output, screen: Screen, grant: FrameGrant, ground: ScreenPicture | None,
                   now: float) -> PresentationResult:
        """The candidate's commit: no planes (the screen's ground), tagged for its grant, on every
        present the pacer allows (module rule, Outcomes)."""
        sequence = self._screens.present(Composition(screen, ()), {}, grant, f"candidate-{grant.grant_id}", None,
                                         ground)
        if not isinstance(sequence, int):
            return _FAILED
        state.pacer.submitted(sequence, now)
        state.submitted = now
        state.shown = frozenset(() if ground is None else (ground.handle,))
        state.seen, state.committed, state.grant, state.aspect = frozenset(), None, None, None
        state.patterned = False
        self._sweep()
        state.last = _PENDING
        return _PENDING

    def _ready(self, local: LocalLayer, binding: OutputBinding, setting: _Setting, *,
               live: bool = False, at: float | None = None) -> ScreenPicture | Literal["pending", "failed"]:
        """`local`'s finished picture for `setting` (module rule), else "pending" with the picture
        owed to `finish`; a video's decode started when it has none (a still's is started by
        `finish`, module rule). `live`: for a present (a video starts, module rule), not a
        prepare; `at`: the present's plan time, when it has one. No GPU work."""
        if local.layer.presentation == "black":
            return self._black(binding.output_id, setting.size)
        drawn = self._hold(local)
        entry = self._layers.get(drawn)
        if entry is None:
            entry = self._layers[drawn] = self._decode(local, binding, live)
        entry.binding = binding
        if entry.failed:
            return "failed"
        if entry.want != setting:
            self._unsettle()                        # a prepare's, for another setting than the screen's
            entry.want = setting
        if entry.video is None:
            return self._still_ready(entry, setting)
        if live and not entry.started:
            entry.started = True                    # it plays from where the layer is now
            self._play(entry, local.position, first=(
                local.layer.ends_early == "show_first" and at is not None and local.layer.past_its_video(at)))
        elif live and entry.ends_at is not None and entry.video.ended:
            self._play(entry, 0.0, first=local.layer.ends_early == "show_first")
        if entry.failed:
            return "failed"
        return self._video_ready(entry, setting)

    def _play(self, entry: _Layer, position: float, *, first: bool) -> None:
        """Play the entry's video from `position`, or (`first`) take its first frame alone (module
        rule, A video that ends early)."""
        try:
            entry.failed = not entry.video.seek(position)
        except (RuntimeError, ValueError):          # VideoRefused
            entry.failed = True
        layer = entry.local.layer
        entry.first = "owed" if first else None
        entry.ends_at = (None if first or layer.ends_early == "hold_last"
                         else self._clock() + max(0.0, layer.variant.duration - position))

    def _decode(self, local: LocalLayer, binding: OutputBinding, live: bool) -> _Layer:
        """`local`'s entry: a video's decode started; a still's waits for `finish` (module rule,
        When a still is decoded). Failed for a layer with no file or no variant."""
        entry = _Layer(local, binding, started=live)
        variant = local.layer.variant
        try:
            if local.path is None or variant is None:
                raise ValueError("decode_path")
            if variant.duration is not None:
                drawn = drawn_identity(local.layer)
                entry.video = self._videos(local.path, lambda: self._video_frame(drawn))
                entry.failed = not entry.video.seek(local.position)
        except (RuntimeError, ValueError):
            entry.failed = True
        return entry

    @staticmethod
    def _key(entry: _Layer, setting: _Setting) -> tuple[tuple, FrameLights]:
        """Everything a layer's pixels depend on besides its decode (module rule): what a person set, and
        the Frame's lights as the room has them now."""
        return ((setting.target(entry.local.layer), setting.screen.turn, entry.local.layer.crop, setting.placement.aspect,
                setting.operations, setting.drawn.lighting, setting.lights.size_mm, setting.generation), setting.lights)

    def _showable(self, entry: _Layer, setting: _Setting) -> bool:
        """Whether the layer's finished picture may be shown for `setting`: it was finished for it, the
        room's light aside (module rule, The room's light never holds up a picture)."""
        return entry.picture is not None and entry.key is not None and entry.key[0] == self._key(entry, setting)[0]

    @staticmethod
    def _request(entry: _Layer, source: FitSource, setting: _Setting, crop: PhotoCrop | None) -> FitRequest:
        """The fit pass's request for `entry` from `source`: a still's source is its crop window
        already (`crop` CENTRED), a video's frame is cut by the layer's crop."""
        return FitRequest(source, crop, setting.placement.aspect, setting.finish(entry.local.layer),
                          setting.screen.turn, setting.operations, setting.lights, setting.lut)

    def _may_step(self) -> bool:
        """Whether a still's finishing step may be taken now: none was within STEP_GAP (module
        rule, Finishing is off the present path)."""
        return self._clock() - self._stepped >= STEP_GAP * (1 - TOLERANCE)

    def _still_ready(self, entry: _Layer, setting: _Setting) -> ScreenPicture | Literal["pending"]:
        """The still's finished picture for `setting`, its finished draw taken up (one drawn for
        what a person has since changed retired); else "pending"."""
        key = self._key(entry, setting)
        if entry.drawing is not None:
            if entry.drawing_key[0] != key[0]:
                self._retired.append(entry.drawing)     # drawn for what is no longer so
                entry.drawing = None
            elif self._finished(entry.drawing):
                if entry.picture is not None:
                    self._retired.append(entry.picture)
                entry.picture, entry.key, entry.drawing = entry.drawing, entry.drawing_key, None
                entry.serial += 1
        return entry.picture.shown if self._showable(entry, setting) else "pending"

    def _owed_stills(self) -> list[_Layer]:
        """The stills owed a step for what they were last asked (module rule): seen layers first,
        then by start; none drawing (its fence answers first) and none waiting for a fade."""
        owed = [entry for entry in self._layers.values() if self._still_owed(entry) and not self._deferred(entry.local)]
        return sorted(owed, key=lambda entry: (not self._seen(drawn_identity(entry.local.layer)),
                                               entry.local.layer.start))

    def _still_owed(self, entry: _Layer) -> bool:
        """Whether `entry` is a still owed a step for what it was last asked, a fade aside: not
        failed, asked, not drawing (its fence answers first), its picture not finished for it."""
        return (entry.video is None and not entry.failed and entry.want is not None and entry.drawing is None
                and (entry.picture is None or entry.key != self._key(entry, entry.want)))

    def _settle_decoding(self) -> None:
        """The still decode in flight never holds up the others (module rule, When a still is
        decoded): one whose layer now waits for a fade has its result taken once it is done (no
        GPU work, so no step), and one whose layer no longer needs it (its picture is finished for
        what it is asked again, or it failed) is given up, its region forgotten so it decodes again
        when asked."""
        entry = self._decoding
        if entry is None or entry.drawing is not None:
            return
        if self._still_owed(entry):
            if self._deferred(entry.local) and entry.still is not None and entry.source is None:
                result = entry.still.result()
                if result != "pending":
                    self._decoding = None
                    entry.failed = result == "failed"
                    entry.source = None if result == "failed" else result
            return
        self._decoding = None
        if entry.still is not None:
            entry.still.close()
        entry.still = entry.region = None

    def _still_step(self, entry: _Layer) -> bool:
        """One step towards the still's picture for what it was last asked (module rule): its decode
        started (for a new crop window or finish size, once no other still decode is in flight), its
        decode taken, a band of its rows uploaded, or its draw; whether a step was spent (a decode
        not done yet, or waiting for another, spends none)."""
        self._still_ready(entry, entry.want)
        if not self._still_owed(entry):
            return False
        wanted = still_region(entry.local.layer, entry.want.placement)
        if entry.region != wanted:
            if self._decoding is not None and self._decoding is not entry:
                return False                        # one still decode in flight
            if entry.still is not None:
                entry.still.close()
            if entry.texture:
                self._device.delete_texture(entry.texture)
            entry.uploaded, entry.source, entry.texture, entry.region = 0, None, 0, wanted
            self._decoding = entry
            self._stepped = self._clock()
            try:
                entry.still = self._stills(entry.local.path, wanted)
            except (RuntimeError, ValueError):
                entry.still, entry.failed, self._decoding = None, True, None
            return True
        if entry.source is None:
            result = entry.still.result()
            if result == "pending":
                return False                        # nothing taken: no step spent
            self._decoding = None
            self._stepped = self._clock()
            if result == "failed":
                entry.failed = True
            else:
                entry.source = result
            return True
        self._stepped = self._clock()
        source = entry.source
        height = source.size[1]
        try:
            if entry.uploaded < height:
                if not entry.texture:
                    entry.texture = self._device.texture(source.size)
                rows = min(height - entry.uploaded, max(1, BAND_BYTES // source.stride))
                self._device.upload(entry.texture, source.size, source.stride, source.pixels,
                                    (entry.uploaded, rows))
                entry.uploaded += rows
                if entry.uploaded == height:
                    entry.source = replace(source, pixels=b"")     # its pixels are the texture's now
                return True
            setting = entry.want
            request = self._request(entry, FitSource(entry.texture, False, source.size, "srgb", source.alpha),
                                    setting, CENTRED)
            entry.drawing = self._draw(lambda target: self._fitter.draw(request, target),
                                       setting.target(entry.local.layer), opaque=not source.alpha)
            entry.drawing_key = self._key(entry, setting)
        except (RuntimeError, ValueError):          # FitFailed, a Gpu or compositor refusal
            entry.failed = True
        return True

    def _video_ready(self, entry: _Layer, setting: _Setting) -> ScreenPicture | Literal["pending"]:
        """The video's newest finished frame for `setting`, its finished draw taken up (targets laid
        out for another size or turn retired); else "pending"."""
        size = setting.target(entry.local.layer) if entry.targets else None
        if any(picture.target.size != size for picture in entry.targets):
            self._retired += entry.targets          # laid out for another size or turn
            entry.targets, entry.picture = [], None
            if entry.drawing is not None:
                self._requeue(entry, entry.drawing_frame)
                entry.drawing = entry.drawing_frame = None
        if entry.drawing is not None and self._finished(entry.drawing):
            if entry.held is not None and entry.held is not entry.drawing_frame:
                entry.video.done(entry.held)
            entry.held, entry.picture, entry.key = entry.drawing_frame, entry.drawing, entry.drawing_key
            entry.drawing = entry.drawing_frame = None
            entry.serial += 1
        return entry.picture.shown if self._showable(entry, setting) else "pending"

    def _seen(self, drawn: Hashable) -> bool:
        """Whether a screen's last commit shows the picture (player/planes.py `drawn_identity`)."""
        return any(drawn in state.seen for state in self._outputs.values())

    def _may_take(self, drawn: Hashable, entry: _Layer) -> bool:
        """Whether the video takes its decoder's newest frame (module rule): its first, or any once
        it is started and seen; later frames otherwise wait in the decoder."""
        taken = any(frame is not None for frame in (entry.held, entry.waiting, entry.drawing_frame))
        if entry.first is not None and taken:
            return entry.first == "owed" and self._seen(drawn)
        return not taken or (entry.started and self._seen(drawn))

    def _video_source(self, drawn: Hashable, entry: _Layer) -> DmabufFrame | None:
        """The frame `finish` draws for the video: its waiting frame (a started one's only while it
        is seen), else its frame in `picture` again for a new setting; None when none is owed. While
        it plays, a new light alone waits for its next frame (module rule)."""
        if entry.waiting is not None and (not entry.started or self._seen(drawn)):
            return entry.waiting
        if entry.held is None or entry.key == self._key(entry, entry.want):
            return None
        playing = (entry.started and self._seen(drawn) and not entry.video.ended
                   and entry.first is None)
        return None if playing and self._showable(entry, entry.want) else entry.held

    def _video_owed(self, drawn: Hashable, entry: _Layer) -> bool:
        """Whether `finish` would draw a frame of the video now: one owed and a target free."""
        if entry.video is None or entry.failed or entry.want is None or entry.drawing is not None:
            return False
        if self._video_source(drawn, entry) is None:
            return False
        return len(entry.targets) < VIDEO_TARGETS or any(
            picture is not entry.picture and not self._showing(picture) for picture in entry.targets)

    def _draw_video(self, drawn: Hashable, entry: _Layer) -> None:
        """`finish`'s draw of the video: its newest frame taken (`_may_take`) and the frame owed
        drawn into a released target and fenced, one draw per call (module rule)."""
        setting = entry.want
        try:
            self._video_ready(entry, setting)
            if self._may_take(drawn, entry):
                self._take(entry)
            if entry.drawing is not None:
                return
            source = self._video_source(drawn, entry)
            target = None if source is None else self._released(entry, setting.target(entry.local.layer))
            if target is None:
                return
            texture = self._device.import_frame(source)
            request = self._request(entry, FitSource(texture, True, source.size, "bt709", False), setting,
                                    entry.local.layer.crop)
            self._fitter.draw(request, target.target)
            target.fence = self._device.fence()
            entry.drawing, entry.drawing_key, entry.drawing_frame = target, self._key(entry, setting), source
            if source is entry.waiting:
                entry.waiting = None
        except (RuntimeError, ValueError):          # FitFailed, a Gpu refusal
            entry.failed = True

    def _take(self, entry: _Layer) -> None:
        """The decoder's newest frame waits to be drawn."""
        frame = entry.video.latest()
        if frame is not None and entry.first == "owed":
            entry.first = "taken"
        self._requeue(entry, frame)

    @staticmethod
    def _requeue(entry: _Layer, frame: DmabufFrame | None) -> None:
        """`frame` waits to be drawn, unless a newer one already does (the older goes back)."""
        if frame is None or frame is entry.held or frame is entry.waiting:
            return
        if entry.waiting is not None:
            if entry.waiting.serial > frame.serial:
                entry.video.done(frame)
                return
            entry.video.done(entry.waiting)
        entry.waiting = frame

    def _released(self, entry: _Layer, size: tuple[int, int]) -> _Picture | None:
        """The first of the video's targets the screen has released and that holds neither its
        finished picture nor a draw, its VIDEO_TARGETS targets of `size` made together first when it
        has fewer (module rule, A video's targets are made together); None when every one is in
        use."""
        while len(entry.targets) < VIDEO_TARGETS:
            target = self._device.target(size, opaque=True)
            shown = self._screens.import_picture(target)
            if shown is None:
                self._device.free(target)
                raise RuntimeError("picture_refused")
            entry.targets.append(_Picture(target, shown))
        for picture in entry.targets:
            if picture is not entry.picture and picture is not entry.drawing and not self._showing(picture):
                return picture
        return None

    def _black(self, output_id: str, size: tuple[int, int]) -> ScreenPicture | Literal["pending", "failed"]:
        """The Output's one black picture of `size`, shared by its screen's ground and every black
        layer on it; owed to `finish` when there is none, "pending" until the GPU has finished it,
        "failed" once when `finish` could not draw it (then owed again)."""
        picture = self._blacks.get((output_id, size))
        if picture is None:
            self._unsettle()                        # a present retires or takes up what is owed here
            if (output_id, size) in self._refused_blacks:
                self._refused_blacks.discard((output_id, size))
                return "failed"
            self._owed_blacks.add((output_id, size))
            return "pending"
        return picture.shown if self._finished(picture) else "pending"

    def _keep_blacks(self, output_id: str, sizes: set[tuple[int, int]]) -> None:
        """Retire the Output's black pictures of any size but `sizes` (module rule, The screen's
        ground), freed once no commit shows them; none of another size stays owed."""
        for key in [key for key in self._blacks if key[0] == output_id and key[1] not in sizes]:
            self._retired.append(self._blacks.pop(key))
        for kept in (self._owed_blacks, self._refused_blacks):
            kept.difference_update({key for key in kept if key[0] == output_id and key[1] not in sizes})

    def _draw(self, paint: Callable[[Target], None], size: tuple[int, int], *, opaque: bool) -> _Picture:
        """A new target of `size` painted (the fit pass's or the pattern pass's draw) and fenced,
        imported by the compositor. RuntimeError (or the pass's ValueError) when the Gpu, the pass
        or the compositor refuses."""
        target = self._device.target(size, opaque=opaque)
        try:
            paint(target)
            fence = self._device.fence()
        except (RuntimeError, ValueError):
            self._device.free(target)
            raise
        shown = self._screens.import_picture(target)
        if shown is None:
            self._device.forget_fence(fence)
            self._device.free(target)
            raise RuntimeError("picture_refused")
        return _Picture(target, shown, fence)

    def _finished(self, picture: _Picture) -> bool:
        """Whether the GPU has finished `picture` (its fence signalled; asked, never waited for)."""
        if picture.fence and self._device.signalled(picture.fence):
            self._device.forget_fence(picture.fence)
            picture.fence = 0
            self._finished_since_frame = True
        return not picture.fence

    def _video_frame(self, drawn: Hashable) -> None:
        """A video's new frame (on the owning thread): recorded as its waiting frame when it takes
        it (`_may_take`); `finish` draws it, never this callback (module rule)."""
        self._only_fences_until = None
        entry = self._layers.get(drawn)
        if entry is None or entry.failed or entry.video is None:
            return
        if self._may_take(drawn, entry):
            self._take(entry)

    def _showing(self, picture: _Picture) -> bool:
        """Whether a commit shows `picture`: its screen's last commit, or one the compositor still
        holds it for."""
        return (any(picture.shown.handle in state.shown for state in self._outputs.values())
                or self._screens.busy(picture.shown))

    def _free(self, picture: _Picture) -> None:
        if picture.fence:
            self._device.forget_fence(picture.fence)
            picture.fence = 0
        self._screens.forget(picture.shown)
        self._device.free(picture.target)

    def _sweep(self) -> None:
        """Free every retired picture no commit shows any more."""
        kept = []
        for picture in self._retired:
            if self._showing(picture):
                kept.append(picture)
            else:
                self._free(picture)
        self._retired = kept


__all__ = ["BAND_BYTES", "FENCE_POLL", "STEP_GAP", "VIDEO_TARGETS", "Device", "Fitter", "Patterns", "PlaneRenderer", "Screens",
           "Still", "StillFactory", "Video", "VideoFactory"]
