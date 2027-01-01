import type { SetupRefusal, SetupToolView, SetupView, SittingView, ToolId } from "../../generated/contract";
import type { Severity } from "../../design/tokens";
import { minuteTime, sinceTime } from "../../timeWords.js";

/*
 * Setting up a Frame by eye, in words (decisions 0048, 0065): how each tool stands, how one ended and why
 * one can't start. A step's own words, buttons and pictures come from Central's setup file; nothing here
 * decides an order or a value. Pure: no React, no request.
 */

/** Every reason Central refuses a step of the setup, in words. */
export const SETUP_REFUSAL_WORDS: Record<SetupRefusal, string> = {
  unknown_frame: "This Frame no longer exists.",
  frame_unbound: "Choose which Node and HDMI port feed this Frame first (Hardware tab).",
  no_display: "Photo Wall sees no TV on this Frame yet. Turn it on, then try again.",
  no_screen: "This TV has not said how large its picture is. Turn it on, then try again.",
  session_open: "This TV's picture is being changed on the Picture tab. Press Done or Revert there first.",
  setup_open: "This Frame is being set up. Finish or stop that first.",
  trial_open: "This Frame's position or lighting is being changed. Press Done or Revert there first.",
  lamps_busy: "Another Frame's setup is using the room's lamps. Finish or stop it first.",
  setup_ended: "This step ended, or was opened somewhere else. What you matched is kept.",
  stale_sequence: "That was answered already, perhaps on another phone. Here is the step it is at now.",
  not_an_answer: "That answer belongs to an earlier step. Here is the step it is at now.",
  too_light: "It is still light outside. This one needs the dark: come back this evening.",
  no_sun: "The sun is down. Come back while it is up.",
  no_daylight: "No daylight is set for this room yet. Add a window light under House, Lights.",
  lights_refused: "Photo Wall could not keep that light: this Frame has as many lights as it takes, or a light was removed.",
};

/** The greys of a TV that hides fine patterns, before a second match of the lights together. */
export const UNPROVED = "This TV hides fine patterns, so its greys come from your lamp matches, and nothing has checked them "
  + "yet. Matching the lamps once more checks them.";
export const ROOM_OFF = "The room and its lamps do not add up yet. Match the lamps you use most again, at tonight's level.";

/** What a refusal says; a code outside the contract by what happened. */
export function refusalWords(code: string): string {
  if (code === "unreachable") return "Photo Wall did not answer. Check the connection, then try again.";
  return code in SETUP_REFUSAL_WORDS ? SETUP_REFUSAL_WORDS[code as SetupRefusal] : "That did not work. Try it again.";
}

export const GROUPS: readonly { group: SetupToolView["group"]; title: string }[] = [
  { group: "tv", title: "The TV" }, { group: "photo-wall", title: "Photo Wall" }, { group: "check", title: "Look and check" },
];

type Standing = SetupToolView["state"];
export const STANDING_MARKS: Record<Standing, Severity> = {
  "to-do": "todo", done: "ok", unsure: "unknown", patchy: "notice", skipped: "notice", drifts: "notice", unfinished: "todo",
  "again-light": "todo", "again-tv": "todo", "again-lamp": "todo", off: "todo", guess: "unknown",
};
const ONE_MATCH = "One card match brings it up to date.";
const LACKS = { dark: "After dark", day: "By day" } as const;
/** The tools a card match settles; the others are looked at again. */
const MATCHED: ReadonlySet<ToolId> = new Set<ToolId>(["brightness", "room", "lamps", "daylight"]);

function standingWords(tool: SetupToolView, now: number | null): string {
  const when = tool.at === null ? "" : ` · ${sinceTime(tool.at, now ?? undefined)}`;
  switch (tool.state) {
    case "to-do": return tool.tool === "lamps" && tool.done !== null && tool.done > 0 ? `${tool.done} of ${tool.of} matched` : tool.about;
    case "done":
      if (tool.tool === "lamps") return `${tool.done} of ${tool.of} matched${when}`;
      if (tool.tool === "daylight") return `${tool.done} ${tool.done === 1 ? "sample" : "samples"}${when}`;
      return `Done${when}`;
    case "unsure": return "You couldn't tell. Photo Wall's standard is used.";
    case "patchy": return "Patchy. Photo Wall does without it.";
    case "skipped": return "Skipped. This TV doesn't show fine patterns truly.";
    case "drifts": return "The TV changes its own light. Your matches count, and may drift.";
    case "unfinished": return "Not finished. Nothing else changed.";
    case "again-light": return `Made before you changed Brightness. ${ONE_MATCH}`;
    case "again-tv": return MATCHED.has(tool.tool) ? `Made before the TV changed. ${ONE_MATCH}` : "The TV changed since. Look once more.";
    case "again-lamp": return "A lamp, the card or your seat changed since. Match it again.";
    case "off": return "Boxes showed. Correct them here.";
    case "guess": return "A guess, until you match it by day";
  }
}

/** A tool on the list: how it stands, and when it can be used if that is not now. */
export function toolWords(tool: SetupToolView, now: number | null): string {
  if (tool.lacks === null) return standingWords(tool, now);
  const wait = LACKS[tool.lacks];
  return tool.state === "to-do" || tool.state === "guess" ? wait : `${standingWords(tool, now)} ${wait}.`.replace(/([^.]) (After|By)/, "$1. $2");
}

export const toolName = (view: SetupView, tool: ToolId): string => view.tools.find((each) => each.tool === tool)?.name ?? "";
export const toolLacks = (view: SetupView, tool: ToolId): SetupToolView["lacks"] => view.tools.find((each) => each.tool === tool)?.lacks ?? null;

/** Nothing has been done yet on the way the big button follows. */
export const isNew = (view: SetupView): boolean =>
  view.tools.every((tool) => tool.state === "to-do" || tool.state === "guess");

/** What goes on from here, in words: a button's, or a line's when it has to wait. */
export function nextWords(view: SetupView): { tool: ToolId; label: string; waits: string | null } | null {
  if (view.next === null) return null;
  const name = toolName(view, view.next);
  const lacks = toolLacks(view, view.next);
  return { tool: view.next, label: `First evening: ${isNew(view) ? "start" : "go on"} with ${name}`,
    waits: lacks === null ? null : `Next on the first evening: ${name}, ${lacks === "dark" ? "after dark" : "by day"}.` };
}

const DONE: Partial<Record<ToolId, string>> = {
  "tv-settings": "The TV's settings are done.",
  black: "Black is set.",
  "grey-band": "The grey band is even.",
  holds: "The TV keeps its light steady.",
  brightness: "Brightness is set, and white on the screen matches paper.",
  greys: "The greys are right.",
  shadows: "The shadows are kept.",
  difference: "The first evening is done. Your photos stay as you left them.",
  seat: "Nothing stands out from your seat.",
  whites: "The TV shows its brightest steps.",
};

/** What each ending means, and what comes next. Nothing here ends the setup: the list always goes on. */
export function endedWords(tool: ToolId | null, ended: string): string {
  if (ended === "done") return (tool === null ? undefined : DONE[tool]) ?? "Kept.";
  return ({
    unsure: "That's fine. Photo Wall keeps its standard setting, and you can look again any time.",
    patchy: "This TV draws fine patterns its own way. That's fine: Photo Wall works the greys out from your lamps instead.",
    drifts: "This TV changes its own light. Your matches count all the same, and are marked “may drift”.",
    matches: "Your room matches.",
    off: ROOM_OFF,
    sample: "Kept as a daylight sample.",
    "greys-off": "The lamps do not add up: the greys need another look, about two minutes. Your matches are kept.",
    "white-clips": "The brightest steps merge into white. Turn the TV's Contrast down a little, then look again.",
    fades: "The picture fades from there. No setting changes that: turn or tilt the Frame towards where people sit.",
    "fine-tune": "Kept. Matching each lamp, and daylight, makes the picture follow the room.",
    "changed-tv": "Noted. Look at Black, the grey band and Does it hold again, then match the card once. Your lamps stay matched.",
    "changed-lamp": "Noted. Match that lamp again, then tonight's room.",
    "changed-seat": "Noted. Match tonight's room again.",
    stopped: "Stopped. What you matched is kept.",
  } as Record<string, string>)[ended] ?? "Kept.";
}

/** What an ending leads to, when it is not simply the list's own next. */
export const ENDED_NEXT: Readonly<Record<string, ToolId>> = {
  off: "lamps", "greys-off": "greys", "white-clips": "whites", "fine-tune": "lamps", "changed-lamp": "lamps", "changed-seat": "room",
};

/** "First evening · 3 of 7". */
export const placeWords = (sitting: SittingView): string | null =>
  sitting.place === null ? null : `First evening · ${sitting.place[0]} of ${sitting.place[1]}`;

/** The lamps a step waits for, once waiting has taken long enough to say so (at once for one switched by hand). */
export function waitingWords(sitting: SittingView): string | null {
  const byHand = sitting.waiting.filter((light) => light.by_hand);
  const named = (lights: readonly { name: string }[]) => lights.map((light) => light.name).join(", ");
  if (byHand.length > 0) {
    const on = byHand.filter((light) => light.level > 0);
    const off = byHand.filter((light) => light.level === 0);
    return [on.length > 0 ? `Switch on: ${named(on)}.` : "", off.length > 0 ? `Switch off: ${named(off)}.` : ""].filter(Boolean).join(" ");
  }
  if (!sitting.late || sitting.waiting.length === 0) return null;
  return `Not followed yet: ${named(sitting.waiting)}.`;
}

export const CLOSENESS_WORDS = {
  close: "A close match. Kept.",
  rough: "A rough match: hard to judge in this light. Kept.",
  beyond: "The screen can't get that bright. Kept at its brightest.",
} as const;

export type OffKind = "too-bright" | "too-dim" | "too-warm" | "too-cool";
export const OFF_WORDS: Record<OffKind, string> = {
  "too-bright": "Too bright", "too-dim": "Too dim", "too-warm": "Too orange", "too-cool": "Too blue",
};

/** "A little dimmer until 7:41 am." */
export function holdWords(hold: { brighter: number; warmer: number; until: number }): string {
  const parts = [
    ...(hold.brighter === 0 ? [] : [`${Math.abs(hold.brighter) > 1 ? "Two steps" : "A little"} ${hold.brighter > 0 ? "brighter" : "dimmer"}`]),
    ...(hold.warmer === 0 ? [] : [`${Math.abs(hold.warmer) > 1 ? "two steps" : "a little"} ${hold.warmer > 0 ? "warmer" : "cooler"}`]),
  ];
  const said = parts.join(", ");
  return `${said.charAt(0).toUpperCase()}${said.slice(1)} until ${minuteTime(hold.until)}`;
}
