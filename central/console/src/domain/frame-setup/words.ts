import type { ClosedView, SetupRefusal, SetupToolView, SetupView, SittingView, ToolId } from "../../generated/contract";
import type { Severity } from "../../design/tokens";
import { minuteTime, sinceTime } from "../../timeWords.js";

/*
 * Setting up a Frame by eye, in words (decisions 0048, 0066): how each tool stands, how one ended and why
 * one can't start. A step's own words, buttons and pictures come from Central's setup file; nothing here
 * decides an order or a value. Pure: no React, no request.
 */

/** Every reason Central refuses a step of the setup, in words. */
export const SETUP_REFUSAL_WORDS: Record<SetupRefusal, string> = {
  unknown_frame: "This Frame no longer exists.",
  frame_unbound: "Choose which Node and HDMI port feed this Frame first (Hardware tab).",
  no_display: "Hearth sees no TV on this Frame yet. Turn it on, then try again.",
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
  lights_refused: "Hearth could not keep that light: this Frame has as many lights as it takes, or a light was removed.",
};

/** The greys of a TV that hides fine patterns, before a second match of the lights together. */
export const UNPROVED = "This TV hides fine patterns, so its greys come from your lamp matches, and nothing has checked them "
  + "yet. Matching the lamps once more checks them.";
export const ROOM_OFF = "The room and its lamps do not add up yet. Match the lamps you use most again, at tonight's level.";

/** What a refusal says; a code outside the contract by what happened. */
export function refusalWords(code: string): string {
  if (code === "unreachable") return "Hearth did not answer. Check the connection, then try again.";
  return code in SETUP_REFUSAL_WORDS ? SETUP_REFUSAL_WORDS[code as SetupRefusal] : "That did not work. Try it again.";
}

export const GROUPS: readonly { group: SetupToolView["group"]; title: string }[] = [
  { group: "tv", title: "The TV" }, { group: "photo-wall", title: "Hearth" }, { group: "check", title: "Look and check" },
];

type Standing = SetupToolView["state"];
export const STANDING_MARKS: Record<Standing, Severity> = {
  "to-do": "todo", done: "ok", unsure: "unknown", patchy: "notice", skipped: "notice", drifts: "notice", limit: "notice",
  "again-light": "todo", "again-tv": "todo", "look-again": "todo", "again-lamp": "todo", off: "todo", guess: "unknown",
};
const ONE_MATCH = "One card match brings it up to date.";
const AGAINST_PAPER = "Set it against paper again.";
const LACKS = { dark: "After dark", day: "By day" } as const;

function standingWords(tool: SetupToolView, now: number | null): string {
  const when = tool.at === null ? "" : ` · ${sinceTime(tool.at, now ?? undefined)}`;
  switch (tool.state) {
    case "to-do": return tool.tool === "lamps" && tool.done !== null && tool.done > 0 ? `${tool.done} of ${tool.of} matched` : tool.about;
    case "done":
      if (tool.tool === "lamps") return `${tool.done} of ${tool.of} matched${when}`;
      if (tool.tool === "daylight") return `${tool.done} ${tool.done === 1 ? "sample" : "samples"}${when}`;
      return `Done${when}`;
    case "unsure": return "You couldn't tell. Hearth's standard is used.";
    case "patchy": return "Patchy. Hearth does without it.";
    case "skipped": return "Skipped. This TV doesn't show fine patterns truly.";
    case "drifts": return "The TV changes its own light. Your matches count, and may drift.";
    case "limit": return "Done, as far as this TV goes.";
    case "again-light": return tool.tool === "brightness" ? `The TV's light or signal may have changed since. ${AGAINST_PAPER}` : `The TV's light or signal may have changed since. ${ONE_MATCH}`;
    case "again-tv": return tool.tool === "brightness" ? `Set before the TV changed. ${AGAINST_PAPER}` : `Made before the TV changed. ${ONE_MATCH}`;
    case "look-again": return tool.tool === "tv-settings" ? "The TV changed since. Go down the list once more." : "The TV changed since. Look once more.";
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

/** The tool this page followed is over by another page's doing. */
export const ELSEWHERE = "Closed on another page. What you matched is kept.";

const BY_ITSELF: Record<ClosedView["why"], string> = {
  left: "when its page was left", silent: "because its page was closed or asleep for too long",
  "display-gone": "because the TV it was for went away",
};
/** The tool used last, if it closed with nobody's Stop: which, when and why. */
export function closedWords(view: SetupView, now: number | null): string | null {
  const { closed } = view;
  if (closed == null) return null;
  const kept = !closed.same_display ? "" : closed.tool === "tv-settings" ? " What you said of each setting is kept." : " What you finished is kept.";
  return `${toolName(view, closed.tool)} closed ${sinceTime(closed.at, now ?? undefined)}, ${BY_ITSELF[closed.why]}.${kept}`;
}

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

/** What a light that changes does to a match: the choice's name, its two ways, and what each costs. */
export const LIGHT_CHANGES = {
  label: "If a light changes during a match",
  ways: { "start-again": "Start the match again", "carry-on": "Carry on" },
  help: "Starting again keeps the match true to one light. Carrying on never interrupts you, but a match made while a "
    + "light changed may come out too bright or too dim: start it again yourself if the card no longer fits.",
  carryOn: "Carry on where I was",
  carryOnMeans: "From now on, a light that changes won't start a match again on this Frame. The match may come out too bright or too dim: "
    + "start it again yourself if the card no longer fits. To undo this, open “If a light changes during a match” at the end "
    + "of the list of tools.",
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
