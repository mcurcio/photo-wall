import type { CausePlace, FramePlace, FrameStatus, HomeView, Override, Presenting, Problem } from "../generated/contract";
import { crop } from "../patterns/fit-board.fixtures";

/* Home's document in a few states, for the catalogue: a living room wall and a hall, at 21:10 on the
   house clock (Europe/London, a winter evening, so house time is UTC). Every time is Central's. */

const at = (hour: number, minute: number, day = 22) => Date.UTC(2026, 10, day, hour, minute) / 1000;

/** Central's time of the read. */
export const NOW = at(21, 10);

const EVENINGS = { kind: "program" as const, name: "Evenings", scene_id: "evenings", program_id: "evenings", until: at(23, 0) };

function status(frameId: string, over: Partial<FrameStatus> = {}): FrameStatus {
  return { frame_id: frameId, word: "showing", setup: null, since: at(17, 0), because: { row: "showing" }, ...over };
}

/* What each Frame's Node presents: a photo of its own shape per Frame (the catalogue's local pictures, never
   Immich), its window cut as the Player cuts it (contracts/photo_crop.py `crop_window`, centred). */

/** Each fixture photo's shape (width, height), by its asset id. */
const PHOTO_SHAPES: Record<string, [number, number]> = {
  "asset-living-left": [3, 2], "asset-window": [4, 3], "asset-door": [2, 3], "asset-hall-left": [16, 9],
  "asset-hall-right": [1, 1], "asset-next": [4, 5], "asset-portrait": [9, 16],
};

/** The catalogue's picture of a fixture photo, in place of Central's thumbnail address; an unknown one does not load. */
export function fixtureThumbnail(assetId: string): string {
  const shape = PHOTO_SHAPES[assetId];
  return shape === undefined ? "data:text/plain,not-a-picture" : crop(assetId, shape[0], shape[1], 1).src;
}

/** What a Frame of `size` presents: the photo `assetId`, centred, since `since`. */
export function presenting(frameId: string, assetId: string, size: [number, number], since = at(21, 9)): Presenting {
  const aspect = size[0] / size[1];
  const [w, h] = PHOTO_SHAPES[assetId] ?? [1, 1];
  const ratio = w / h;
  const window: Presenting["window"] = ratio > aspect
    ? [(1 - aspect / ratio) / 2, 0, (1 + aspect / ratio) / 2, 1]
    : [0, (1 - ratio / aspect) / 2, 1, (1 + ratio / aspect) / 2];
  return { assignment_id: `a-${frameId}-1`, asset_id: assetId, since, window, aspect };
}

/** Central serves what a Frame presents only while it shows (decision 0039): Showing and Needs a look. */
const SHOWS = new Set(["showing", "needs-a-look"]);

function place(frameId: string, name: string, x: number, y: number, size: [number, number] | null, device: string | null,
  over: Partial<FrameStatus> = {}, playing: FramePlace["playing"] = EVENINGS): FramePlace {
  const frameStatus = status(frameId, over);
  const shows = SHOWS.has(frameStatus.word ?? "") && size !== null;
  return { frame_id: frameId, name, x_mm: x, y_mm: y, size_mm: size, device_id: device,
    playing, status: frameStatus, presenting: shows ? presenting(frameId, `asset-${frameId}`, size) : null };
}

const RESTING: Partial<FrameStatus> = { word: "resting", since: at(21, 0), because: { row: "resting", power: "night-off", until: at(7, 0, 23) } };

function home(frames: { living: FramePlace[]; hall: FramePlace[] }, word: HomeView["house"]["word"], problems: Problem[] = [],
  overrides: Override[] = [], rows: string[] = []): HomeView {
  return {
    change: 1,
    house: { word, problems, frames: rows },
    walls: [
      { surface_id: "living", name: "Living room wall", room: "Living room", frames: frames.living },
      { surface_id: "hall", name: "Hall", room: "Upstairs", frames: frames.hall },
    ],
    overrides,
    now_next: [
      { surface_id: "living", now: EVENINGS, next: { program_id: "mornings", scene_id: "mornings", name: "Mornings", at: at(7, 0, 23) } },
      { surface_id: "hall", now: { kind: "default-scene", name: "family", scene_id: "family" }, next: null },
    ],
  };
}

const LIVING = [
  place("living-left", "Living room left", 0, 0, [1100, 620], "device-a"),
  place("window", "By the window", 1200, 0, [520, 900], "device-a"),
  place("door", "By the door", 1800, 0, [520, 900], "device-b"),
];
const HALL = [
  place("hall-left", "Hall left", 0, 0, [600, 400], "device-b", RESTING, null),
  place("hall-right", "Hall right", 700, 0, [600, 400], "device-b", RESTING, null),
];

/** Every Frame showing or resting, however its Nodes are: a hot one changes nothing here. */
export const ALL_GOOD = home({ living: LIVING, hall: HALL }, "all-good");

/** The same wall with some Frames in another state, and what Home lists of them in Central's order. */
function living(...changed: FramePlace[]): FramePlace[] {
  return LIVING.map((place) => changed.find((each) => each.frame_id === place.frame_id) ?? place);
}

const atNode = (device: string, part: string): CausePlace => ({ kind: "node", device_id: device, part: part as "node" });

const PLAYER_GONE: Partial<FrameStatus> = { word: "not-showing", since: at(21, 4), because: { row: "dark" }, cause_at: atNode("device-a", "player") };
const NODE_GONE: Partial<FrameStatus> = { word: "cant-tell", since: at(20, 51), because: { row: "pi-not-heard" }, cause_at: atNode("device-b", "node") };
const LEFT = place("living-left", "Living room left", 0, 0, [1100, 620], "device-a", PLAYER_GONE);
const WINDOW = place("window", "By the window", 1200, 0, [520, 900], "device-a", PLAYER_GONE);

/** One Frame of each word and a Frame in setup: what Home lists, worst first as Central orders it. */
export const NOT_SHOWING = home({
  living: living(
    place("living-left", "Living room left", 0, 0, [1100, 620], "device-a",
      { word: "needs-a-look", since: at(3, 39), because: { row: "showing-with-trouble" }, cause_at: { kind: "library" } }),
    WINDOW,
    place("door", "By the door", 1800, 0, [520, 900], "device-b", NODE_GONE),
  ),
  hall: [
    place("hall-left", "Hall left", 0, 0, [600, 400], "device-b",
      { word: "getting-ready", since: at(21, 8), because: { row: "dark" }, progress: { step: "preparing-photos", done: 3, total: 12 } }),
    place("hall-right", "Hall right", 700, 0, [600, 400], null,
      { word: null, setup: "needs-a-pi", because: { row: "setup" } }, null),
  ],
}, "not-showing", [], [], ["window", "door", "living-left"]);

/** One Node darkens both Frames it feeds: two rows, one address. */
export const TWO_FRAMES = home({ living: living(LEFT, WINDOW), hall: HALL }, "not-showing", [], [], ["window", "living-left"]);

/** Dark, and no layer says why. */
export const CAUSE_NOT_KNOWN = home({ living: living({ ...WINDOW, status: { ...WINDOW.status, cause_at: null } }), hall: HALL },
  "not-showing", [], [], ["window"]);

/** A restart of one Player: Getting ready, with no row. */
export const RESTARTING = home({
  living: living(
    place("living-left", "Living room left", 0, 0, [1100, 620], "device-a",
      { word: "getting-ready", since: at(21, 9), because: { row: "on-the-way" }, progress: { step: "rebooting" } }),
    place("window", "By the window", 1200, 0, [520, 900], "device-a",
      { word: "getting-ready", since: at(21, 9), because: { row: "on-the-way" }, progress: { step: "rebooting" } }),
  ),
  hall: HALL,
}, "getting-ready");

const HUB: Problem = { code: "hub-unreachable", since: at(20, 58), cause_at: { kind: "central" },
  explains: ["living-left", "window", "door", "hall-left", "hall-right"] };
const cantHear = (frame: FramePlace): FramePlace => ({ ...frame, playing: null, presenting: null,
  status: status(frame.frame_id, { word: "cant-tell", since: at(20, 58), because: { row: "central-cant-hear" }, cause_at: { kind: "central" } }) });

/** Central can't reach any Node: one card for the house, and no row. */
export const HOUSE_TROUBLE = home({ living: LIVING.map(cantHear), hall: HALL.map(cantHear) }, "cant-tell", [HUB]);

const HOLD: Override = { kind: "power-hold", id: "hold-1", frame_ids: ["hall-left", "hall-right"], power: "off", by: null,
  started_at: at(20, 0), until: at(23, 0) };
const held = (frame: FramePlace): FramePlace => ({ ...frame, presenting: null,
  status: status(frame.frame_id, { word: "resting", since: at(20, 0), because: { row: "resting", power: "hold", until: at(23, 0) }, override: HOLD }) });

/** All off on the hall until 23:00: the hold with its way back. */
export const HELD = home({ living: LIVING, hall: HALL.map(held) }, "all-good", [], [HOLD]);

/** A failure while its display is off on purpose (finding F1): Needs a look, and when it won't show. */
export const WONT_SHOW = home({
  living: LIVING,
  hall: [
    place("hall-left", "Hall left", 0, 0, [600, 400], "device-b", {
      word: "needs-a-look", since: at(21, 4), because: { row: "wont-show", power: "night-off", until: at(7, 0, 23) },
      cause_at: atNode("device-b", "player"),
    }, null),
    HALL[1],
  ],
}, "needs-a-look", [], [], ["hall-left"]);

/** No Frame yet. */
export const EMPTY: HomeView = { change: 0, house: { word: "all-good", problems: [] }, walls: [], overrides: [], now_next: [] };

/** `home` with the Frame `frameId` presenting the photo `assetId` from `since`: what its Node states after a Skip. */
export function presentingOn(view: HomeView, frameId: string, assetId: string, since = NOW - 3): HomeView {
  return {
    ...view,
    walls: view.walls.map((wall) => ({
      ...wall,
      frames: wall.frames.map((each) => (each.frame_id !== frameId || each.size_mm === null ? each
        : { ...each, presenting: { ...presenting(frameId, assetId, each.size_mm, since), assignment_id: `a-${frameId}-2` } })),
    })),
  };
}
