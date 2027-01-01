import type { SetupLightView, SetupStepView, SetupToolView, SetupView, SittingView, Sketch, ToolId } from "../../generated/contract";

/** A Thursday evening after dark (Central's clock). */
export const EVENING = 1_798_776_600;
const HOUR = 3600;

const light = (id: string, name: string, on: boolean, matched: boolean): SetupLightView => ({
  light: id, name, on, asked: true, reaches: matched ? true : null, matched_at: matched ? EVENING - HOUR : null,
  closeness: matched ? "close" : null,
});
export const LIGHTS: SetupLightView[] = [
  light("sofa", "Sofa lamp", true, true), light("ceiling", "Ceiling", true, true), light("reading", "Reading lamp", false, false),
  light("shelf", "Shelf lights", false, false),
];

const TOOLS: readonly [ToolId, SetupToolView["group"], string, string][] = [
  ["tv-settings", "tv", "The TV's settings", "The settings no picture can show"],
  ["holds", "tv", "Does it hold?", "Stop the TV dimming by itself"],
  ["black", "tv", "Black", "Does the TV read the signal's darkest steps?"],
  ["grey-band", "tv", "Fine detail", "Picture size and sharpness"],
  ["whites", "tv", "Contrast and color", "Is bright detail lost?"],
  ["brightness", "tv", "Brightness, against paper", "The TV's own light, by the remote"],
  ["room", "photo-wall", "Tonight's room", "The paper match, with your lamps as they are"],
  ["greys", "photo-wall", "Greys", "Four areas, corrected only if boxes show"],
  ["lamps", "photo-wall", "Each lamp", "One lamp at a time, after dark"],
  ["daylight", "photo-wall", "Daylight", "By day, a few minutes"],
  ["shadows", "photo-wall", "Shadows", "Lighter or darker, on your photo"],
  ["difference", "check", "See the difference", "Before and after, on your photo"],
  ["seat", "check", "Look from your seat", "Reflections, uneven light, angle"],
  ["changed", "check", "Something changed", "The TV, its input, a lamp, the card or your seat"],
];
/** The list, each tool as it stands: those not named are still to do. */
const tools = (stands: Partial<Record<ToolId, Partial<SetupToolView>>>): SetupToolView[] => TOOLS.map(([tool, group, name, about]) => ({
  tool, group, name, about, state: "to-do", at: null, done: null, of: null, lacks: null, ...stands[tool],
}));
const ago = (hours: number): Partial<SetupToolView> => ({ state: "done", at: EVENING - hours * HOUR });
const BY_DAY: Partial<SetupToolView> = { state: "guess", done: 0, lacks: "day" };
const THE_TV = { "tv-settings": ago(49), holds: ago(49), black: ago(49), "grey-band": ago(49), whites: ago(49) };

export const NEW: SetupView = {
  frame_id: "lobby", display_name: "Samsung QN43Q8F", tools: tools({ lamps: { done: 0, of: 4 }, daylight: BY_DAY }),
  first_evening: ["tv-settings", "holds", "black", "grey-band", "whites", "brightness", "room", "greys", "difference"],
  next: "tv-settings", lights: LIGHTS.map((each) => ({ ...each, reaches: null, matched_at: null, closeness: null })),
  room_off: false, unproved: false, sitting: null, hold: null, light_changes: "start-again", ended: null,
};
export const PARTLY: SetupView = {
  ...NEW, lights: LIGHTS, next: "greys",
  tools: tools({ ...THE_TV, brightness: ago(1), holds: ago(1), room: ago(1), lamps: { done: 2, of: 4, at: EVENING - HOUR }, daylight: BY_DAY }),
};
/** Every other way a tool can stand. */
export const MIXED: SetupView = {
  ...PARTLY, next: "brightness",
  tools: tools({
    ...THE_TV, black: { state: "unsure", at: EVENING - HOUR }, "grey-band": { state: "patchy", at: EVENING - HOUR },
    holds: { state: "drifts", at: EVENING - HOUR }, brightness: { state: "again-light", at: EVENING - 50 * HOUR }, greys: { state: "skipped" },
    room: { state: "again-light", at: EVENING - 50 * HOUR }, lamps: { state: "again-lamp", at: EVENING - 50 * HOUR, done: 3, of: 4 },
    daylight: { state: "again-light", at: EVENING - 50 * HOUR, done: 1, lacks: "day" }, whites: { state: "limit", at: EVENING - HOUR },
    "tv-settings": { state: "look-again", at: EVENING - 50 * HOUR },
  }),
};
export const BY_DAYLIGHT: SetupView = {
  ...NEW, next: "brightness",
  tools: tools({ ...THE_TV, brightness: { lacks: "dark" }, room: { lacks: "dark" }, lamps: { lacks: "dark", done: 0, of: 4 }, daylight: { state: "guess", done: 0 } }),
};
export const FINISHED: SetupView = {
  ...PARTLY, next: null,
  tools: tools({
    ...THE_TV, brightness: ago(1), holds: ago(1), greys: ago(1), room: ago(1), lamps: { ...ago(1), done: 4, of: 4 },
    daylight: { ...ago(9), done: 3, lacks: "day" }, shadows: ago(1), difference: ago(1), seat: ago(1),
  }),
};

const lit = (at: [number, number, number, number], fill: string) => ({ kind: "lit" as const, at, fill });
const sketch = (caption: string, screen: string): Sketch => ({
  caption, screen: [3840, 2160], view: [1100, 0, 1600, 1100],
  boxes: [lit([0, 0, 3840, 2160], screen), { kind: "card", at: [1650, 200, 520, 700], fill: "#f6e7cf" }],
});
/** Steps as Central words them, one per control: the setup file's own words change without these. */
export const STEP: SetupStepView = {
  step: "room", control: "pad", title: "Tonight's room", hint: null,
  say: ["Your lamps stay as they are. From your seat, make the screen around the card match the card."],
  buttons: [{ choice: "brighter", label: "Brighter" }, { choice: "dimmer", label: "Dimmer" }, { choice: "close-enough", label: "Close enough" }],
  checklist: [], right: sketch("Right: card and screen look the same", "#f6e7cf"),
  wrong: [sketch("Not yet: the screen is brighter", "#ffffff"), sketch("Not yet: the screen is darker", "#a99c88")],
};
const plain = (title: string): Sketch => ({ caption: title, screen: [3840, 2160], view: [0, 0, 3840, 2160], boxes: [lit([0, 0, 3840, 2160], "#000000")] });
const choices = (...labels: string[]) => labels.map((label) => ({ choice: label.toLowerCase().replaceAll(" ", "-"), label }));
const words = (step: Partial<SetupStepView>): SetupStepView => ({ ...STEP, control: "choices", right: null, wrong: [], ...step });
export const STEPS = {
  settings: words({ step: "tv-settings", control: "checklist", title: "The TV's settings",
    say: ["With the TV's remote, go down this list."], buttons: [{ choice: "next", label: "That's the list" }],
    checklist: [
      { control: "picture-mode", name: "Picture Mode", path: "All Settings, Picture", value: "Filmmaker Mode, else Movie", why: "It changes the picture least.",
        no_picture: "It is where the other settings start from.", said: "done" },
      { control: "eye-comfort", name: "Eye Comfort Mode", path: null, value: "Off", why: "It makes the picture warmer and dimmer in the evening.",
        no_picture: "It follows the clock, not the picture.", said: null },
      { control: "motion", name: "Picture Clarity", path: null, value: "Off", why: "It invents pictures between the real ones.",
        no_picture: "The test pictures stand still.", said: "not-on-tv" },
    ] }),
  black: words({ step: "black", title: "Dark squares", hint: "Photo Wall now sends black another way. Look once more.",
    say: ["Two rows of dark squares are on black. Can you see any in the top row?"],
    buttons: choices("Yes, in the top row", "None in the top row", "Can't tell"), right: plain("Right: some squares in the top row") }),
  fix: words({ step: "lines-fix", control: "checklist", title: "Turn sharpness down",
    say: ["Turn it down until the glow along the black lines is gone."], buttons: [{ choice: "next", label: "Look again" }],
    right: plain("Right: a clean black line"), wrong: [plain("Not right: a bright glow beside it")],
    checklist: [{ control: "sharpness", name: "Sharpness", path: "Picture, Expert Settings", value: "0", why: "It draws bright edges that no print has.",
      no_picture: null, said: "done" }] }),
  reaches: words({ step: "reaches", control: "lights", title: "Which lights reach this Frame?",
    say: ["The lights that are on now are ticked."], buttons: choices("Next") }),
  where: words({ step: "lamp-where", control: "place", title: "Sofa lamp", say: ["It's on by itself. Tap where it is, as you face the Frame."],
    buttons: choices("Across the room", "It doesn't reach this Frame"), right: plain("The Frame is black for this step") }),
  next: words({ step: "lamp-next", title: "Sofa lamp is done", say: ["2 to go: Reading lamp, Shelf lights."],
    buttons: [{ choice: "next", label: "Next lamp" }, { choice: "undo", label: "Undo" }], right: plain("The Frame is black for this step") }),
  which: words({ step: "changed-lamp", control: "lamp", title: "Which lamp?", say: ["Only that lamp and tonight's room are matched again."], buttons: [] }),
  difference: words({ step: "difference", title: "See the difference", say: ["This is your photo with everything set up."],
    buttons: choices("Show before", "Dimmer", "Brighter", "Less orange", "More orange", "Good enough, stop here", "Fine-tune") }),
} as const;

export const SITTING: SittingView = {
  sitting_id: "7d1f0c1e-2d4a-4f6b-9c8e-1a2b3c4d5e6f", sequence: 5, tool: "room", step: STEP, place: null, can_restart: true, can_carry_on: false,
  can_skip: false, light: null, low: false, narrowed: 0.4, closeness: null,
  shown: true, waiting: [], late: false, unseen: false,
};
