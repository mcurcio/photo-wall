import type { FramePlace, HomeView, Override } from "../generated/contract";
import { ALL_GOOD, NOW } from "./home.fixtures";

/** Who asked: an operator as Central records them (central/actor.py), served with their name. */
export const MATT = "person:op_abcdefghijklmnop";

/* Home's document with the everyday actions (decision 0036, As built: slice 3), for the catalogue: the same
   living room wall and hall as home.fixtures.ts, each lit Frame with the photo Central's plan shows and what
   Central accepts of it now (`can`). Every time is Central's. */

type Can = NonNullable<FramePlace["can"]>;

/** Every everyday action of a lit Frame showing a photo drawn from a Source, as Central sorts them. */
export const ALL_ASKS: Can = ["never-show", "pause", "previous", "skip"];

const photo = (frameId: string, secured = false): NonNullable<FramePlace["photo"]> => ({
  assignment_id: `a-${frameId}-1`, asset_id: `asset-${frameId}`, since: NOW - 40, secured, presented: true,
});

/** Each lit Frame with its photo and every action; a resting one with none. */
function withAsks(home: HomeView, change: (place: FramePlace) => Partial<FramePlace> = () => ({})): HomeView {
  return {
    ...home,
    walls: home.walls.map((wall) => ({
      ...wall,
      frames: wall.frames.map((place) => {
        const lit = place.status.word === "showing";
        return { ...place, photo: lit ? photo(place.frame_id) : null, can: lit ? ALL_ASKS : [], ...change(place) };
      }),
    })),
  };
}

/** Every lit Frame offers Skip, Previous, Pause and Never show. */
export const EVERYDAY = withAsks(ALL_GOOD);

/** The photo on "Living room left" was placed by hand for its Scene: no Skip and no Previous there. */
export const SECURED = withAsks(ALL_GOOD, (place) => (place.frame_id === "living-left"
  ? { photo: photo(place.frame_id, true), can: ["never-show", "pause"] } : {}));

const PAUSE: Override = { kind: "pause", id: "7a3c1e9b-5f2d-4b8a-9c6e-1d2f3a4b5c6d", frame_ids: ["window"],
  by: MATT, by_name: "Matt", started_at: NOW - 360, until: NOW + 3240 };

/** "By the window" paused for an hour: Showing, "Paused until 22:04", its banner with Carry on. */
export const PAUSED: HomeView = {
  ...withAsks(ALL_GOOD, (place) => (place.frame_id === "window"
    ? { can: ["carry-on", "never-show"], status: { ...place.status, override: PAUSE } } : {})),
  overrides: [PAUSE],
};

const NIGHT_PAUSE: Override = { ...PAUSE, frame_ids: ["hall-left"] };

/** A pause on a Frame resting for Night off: Resting (power wins), the banner says so and keeps Carry on. */
export const PAUSED_UNDER_NIGHT_OFF: HomeView = {
  ...withAsks(ALL_GOOD, (place) => (place.frame_id === "hall-left"
    ? { can: ["carry-on"], status: { ...place.status, override: NIGHT_PAUSE } } : {})),
  overrides: [NIGHT_PAUSE],
};

const GARDEN = { kind: "show-now" as const, name: "Garden", scene_id: "garden", until: NOW + 3240 };
const TAKEOVER: Override = { kind: "takeover", id: "run-garden-1", frame_ids: ["living-left", "window"], name: "Garden",
  by: MATT, by_name: "Matt", started_at: NOW - 360, until: NOW + 3240 };

/** Show now of "Garden" on two Frames until 22:04: its banner with Back to normal. */
export const SHOW_NOW_RUNNING: HomeView = {
  ...withAsks(ALL_GOOD, (place) => (TAKEOVER.frame_ids.includes(place.frame_id)
    ? { playing: GARDEN, status: { ...place.status, override: TAKEOVER } } : {})),
  overrides: [TAKEOVER],
};

/** Show now until it is stopped. */
export const SHOW_NOW_UNTIL_STOPPED: HomeView = { ...SHOW_NOW_RUNNING, overrides: [{ ...TAKEOVER, until: null }] };

/** A pause, a Show now and a hold at once: every kind of banner (the phone's widest case). */
export const EVERY_BANNER: HomeView = {
  ...PAUSED,
  overrides: [
    { kind: "power-hold", id: "hold-1", frame_ids: ["hall-left", "hall-right"], power: "off", by: null, started_at: NOW - 600,
      until: NOW + 6600 },
    PAUSE, TAKEOVER,
  ],
};

/** "By the window" as Home has it with every action. */
export const WINDOW = EVERYDAY.walls[0].frames[1];
