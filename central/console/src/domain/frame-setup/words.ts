import type { Part, SetupRefusal, SetupStepView, SetupView, SittingView } from "../../generated/contract";
import { minuteTime, sinceTime } from "../../timeWords.js";

/*
 * Setting up a Frame by eye, in words (decision 0048): the one home of what each step asks, what its
 * buttons say, how a part ended and why one can't start. Central says which step it is (a code); nothing
 * here decides an order or a value. Pure: no React, no request.
 */

/** Every reason Central refuses a step of the setup, in words. */
export const SETUP_REFUSAL_WORDS: Record<SetupRefusal, string> = {
  unknown_frame: "This Frame no longer exists.",
  frame_unbound: "Choose which Node and HDMI port feed this Frame first (Hardware tab).",
  no_display: "Photo Wall sees no display on this Frame yet. Turn it on, then try again.",
  no_screen: "This display has not said how large its picture is. Turn it on, then try again.",
  session_open: "This display's picture is being changed on the Picture tab. Press Done or Revert there first.",
  setup_open: "This Frame is being set up. Finish or stop that first.",
  trial_open: "This Frame's position or lighting is being changed. Press Done or Revert there first.",
  lamps_busy: "Another Frame's setup is using the room's lamps. Finish or stop it first.",
  setup_ended: "This step ended, or was opened somewhere else. What you matched is kept.",
  stale_sequence: "That was answered already, perhaps on another phone. Here is the step it is at now.",
  not_an_answer: "That answer belongs to an earlier step. Here is the step it is at now.",
  too_light: "It is still light outside. Lamps are matched after dark: come back this evening.",
  no_sun: "The sun is down. Come back while it is up.",
  no_daylight: "No daylight is set for this room yet. Match tonight's room first.",
  room_first: "Match tonight's room first: it is one match, about five minutes.",
  display_dims: "This display changes its own light with the picture, so a match would not hold. Switch off its energy "
    + "saving and automatic brightness, then match tonight's room again.",
  nothing_matched: "Nothing is matched yet. Start with the display.",
  lights_refused: "Photo Wall could not keep that light: this Frame has as many lights as it takes, or a light was removed.",
};

/** The greys of a display that hides fine patterns, before a second match of the lights together. */
export const UNPROVED = "This display hides fine patterns, so its greys come from your lamp matches, and nothing has checked them "
  + "yet. Matching the lights once more checks them.";

/** What a refusal says; a code outside the contract by what happened. */
export function refusalWords(code: string): string {
  if (code === "unreachable") return "Photo Wall did not answer. Check the connection, then try again.";
  return code in SETUP_REFUSAL_WORDS ? SETUP_REFUSAL_WORDS[code as SetupRefusal] : "That did not work. Try it again.";
}

export const PART_NAMES: Record<Part, string> = {
  display: "The display",
  greys: "Greys",
  room: "Tonight's room",
  lights: "Lights",
  daylight: "Daylight",
  print: "Paper",
  white: "Whites",
  deeper: "Deeper evenings",
  check: "Check against the card",
  changed: "The display's settings changed",
};

const DISPLAY_AGAIN = "Its settings changed: match the card once";

/** A line of "Set up this Frame": its state in words; `now`, when the page read it (Central's clock). */
export function stepWords(step: SetupStepView, now: number | null): string {
  const when = step.at == null ? "" : ` · ${sinceTime(step.at, now ?? undefined)}`;
  switch (step.part) {
    case "display":
      return step.state === "to-do" ? "Not set up" : step.state === "again" ? DISPLAY_AGAIN : `Ready${when}`;
    case "greys":
      return { "to-do": "Not looked at", done: `Ready${when}`, again: "Some stood out: correct them",
        stopped: "This display can't be corrected by eye", guess: "" }[step.state];
    case "room":
      return step.state === "to-do" ? "Not matched" : step.state === "stopped" ? "The display changes its own light" : `Matched${when}`;
    case "lights":
      return step.of === 0 ? "No lights in this room yet" : step.done === 0 ? "All a guess" : `${step.done} of ${step.of} matched`;
    default:
      return step.done == null || step.done === 0 ? "A guess. Match it once by day"
        : `${step.done} ${step.done === 1 ? "sample" : "samples"}${when}`;
  }
}

/** The way on, named: "Next: Reading lamp". */
export function nextWords(view: SetupView): string | null {
  if (view.next === null) return null;
  if (view.steps.every((step) => step.state === "to-do" || step.state === "guess")) return "Start with the display";
  return `Next: ${view.next === "lights" && view.next_light !== null ? view.next_light : PART_NAMES[view.next]}`;
}

/** What each ending means, and what comes next. */
export function endedWords(part: Part | null, ended: string): string {
  if (ended === "done") {
    return ({
      display: "The display is ready. Its own light is at full for now.",
      greys: "The greys are right.",
      room: "Right for tonight's lamps. Each light is still a guess.",
      print: "The Frame is set up. Match daylight once, any day the sun is up.",
      white: "The display shows its lightest steps.",
      deeper: "Evening blacks are deeper now, and every light followed.",
      changed: "The new settings are matched, and every light followed.",
    } as Partial<Record<Part, string>>)[part ?? "check"] ?? "Kept.";
  }
  return ({
    "greys-next": "The display is ready. Some squares stood out, so correct the greys next: about three minutes.",
    "fine-patterns": "This display does not show fine patterns truly, so the greys can't be corrected this way. Photo Wall "
      + "works them out from your lamps instead: match them all, and it checks they add up.",
    "match-tonight": "Kept. After dark, match the card once and every light follows the new settings.",
    "display-dims": SETUP_REFUSAL_WORDS.display_dims,
    matches: "Your room matches.",
    off: "The room and its lights do not add up yet. Match the lights you use most again, at tonight's level.",
    "greys-off": "The lights do not add up: the greys need another look, about two minutes. Your matches are kept.",
    sample: "Kept as today's sample.",
    "white-clips": "The lightest steps merge into white. Turn the display's Contrast down a little, then look again.",
    "blacks-glow": "Glowing blacks are the display's own light. Deeper evenings turns it down: one control, then one match.",
    "too-bright": "Check it against the card: only the card can say by how much.",
    "too-dim": "Check it against the card: only the card can say by how much.",
    "wrong-colour": "Check it against the card: it asks about colour too.",
    stopped: "Stopped. What you matched is kept.",
  } as Record<string, string>)[ended] ?? "Kept.";
}

/** What an ending leads to, when it is not simply the list's own next. */
export const ENDED_NEXT: Readonly<Record<string, Part>> = {
  "greys-off": "greys", "blacks-glow": "deeper", "too-bright": "check", "too-dim": "check", "wrong-colour": "check",
  "white-clips": "white",
};

export interface Choice { choice: string; label: string }

/** A step as the page shows it. `kind`: which control answers it. */
export interface AskWords {
  title: string;
  say: readonly string[];
  kind: "choices" | "pad" | "squares" | "lights" | "place";
  choices: readonly Choice[];
}

const say = (choice: string, label: string): Choice => ({ choice, label });
const HINTS: Record<string, string> = {
  drifted: "Something still changes the light by itself. Switch off any energy saver and ambient light setting. Then these steps come once more.",
  "range-changed": "Photo Wall changed how it sends black. Look once more; the picture may have been away for a few seconds.",
  "came-back": "Then once more, from the first square.",
};

const isSamsung = (display: string | null) => display !== null && /samsung/i.test(display);

/** The light being matched, by name. */
const lampOf = (sitting: SittingView) => sitting.light_name ?? "This light";

function padWords(sitting: SittingView): { title: string; say: string[] } {
  const card = sitting.cards.length > 1 ? `card ${sitting.card}` : "the card";
  const match = `From your seat, make the screen match ${card}.`;
  switch (sitting.kind) {
    case "light":
      return { title: sitting.low ? `${lampOf(sitting)}, turned down` : `${lampOf(sitting)}, by itself`,
        say: [...(sitting.low && sitting.level != null
          ? [`Now at ${Math.round(sitting.level * 100)} %, as on a late evening.`] : []), match] };
    case "rest":
      return { title: "What is left", say: ["Every lamp is off. This is the light the house can't switch off.", match] };
    case "together":
      return { title: "Together", say: ["The lights you matched are all on.", match] };
    case "daylight":
      return { title: "Daylight", say: [match] };
    case "anchor":
      return { title: "One match", say: ["Every light you matched follows this one.", match] };
    default:
      return { title: sitting.part === "room" ? "Tonight's room" : "Your room",
        say: ["Your lamps are as they are.", match] };
  }
}

/** The step in words. `display`: the display's name, for its own names of its controls. */
export function askWords(sitting: SittingView, display: string | null): AskWords {
  const samsung = isSamsung(display);
  const hint = sitting.hint !== null && sitting.hint in HINTS ? [HINTS[sitting.hint]] : [];
  const choices = (title: string, lines: string[], ...answers: Choice[]): AskWords =>
    ({ title, say: [...hint, ...lines], kind: "choices", choices: answers });
  switch (sitting.ask) {
    case "plainest": {
      const mode = samsung ? "Filmmaker Mode" : "the Filmmaker or Movie picture mode";
      if (sitting.hint === "still-differ") {
        return choices("The plainest picture, once more", [
          "Something still changes the picture. In the display's menu, one at a time: noise reduction off, colour and contrast "
            + "enhancers off, eco and ambient light modes off, the picture size set to fit the screen. Watch the wide band after each.",
          "From your seat, is the band one even grey now? If nothing helps, go on: Photo Wall works the greys out from your lamps "
            + "instead.",
        ], say("alike", "Yes, one even grey"), say("differ", "No, go on without it"));
      }
      return choices("The plainest picture", [
        "Near the top of the picture is a wide band of five patches. The goal is to change the display's settings until, from "
          + "your seat, the band is one even grey. The thin lines below it do not count.",
        `In the display's own menu, choose ${mode}. Turn sharpness to 0. Switch off everything that changes the picture by `
          + "itself: energy saving, automatic brightness, contrast enhancers, motion smoothing.",
        "Is the band one even grey?",
      ], say("alike", "Yes, one even grey"), say("differ", "No, the patches differ"), say("cannot", "I can't find these settings"));
    }
    case "black":
      return { title: "Black", kind: "squares", choices: [say("none", "I can't see any")],
        say: [...hint, "The Frame shows sixteen dark squares on black, the darkest first. You may not see the first few. Which is the first one you can see?"] };
    case "own-light":
      return choices("The screen's own light", [
        "The whole picture is plain white now.",
        samsung
          ? "In the display's picture settings, find Brightness. On this Samsung it is the light behind the picture. Turn it down, then all "
            + "the way up: the white should get darker, then brighter."
          : "In the display's picture settings, find the light behind the picture, often called Backlight or OLED light. Turn it down, "
            + "then all the way up: the white should get darker, then brighter.",
        "Leave it all the way up and watch for ten seconds. Does the white stay as bright?",
      ], say("followed", "Yes, it stays"), say("drifted", "No, it changes by itself"), say("cannot", "I can't find that control"));
    case "glance":
      return choices("Greys", [
        "The Frame shows four grey squares, each in the middle of a fine pattern. From your seat, each should melt into its pattern.",
        "Is any square clearly lighter or darker than the pattern around it?",
      ], say("none", "None are"), say("some", "Some are"));
    case "square":
      return { title: "Greys", kind: "pad", choices: [say("lighter", "Lighter"), say("darker", "Darker"), say("gone", "Gone")],
        say: [...hint, "From your seat, make the square disappear into the pattern around it."] };
    case "comes-back":
      return choices("Greys", ["All the squares again. Does any come back?"], say("no", "No"), say("yes", "Yes, one does"));
    case "reaches":
      return { title: "Which lights reach this Frame?", kind: "lights", choices: [say("tick", "Next")],
        say: ["The lights on now are ticked. Untick any whose light does not fall on the Frame."] };
    case "hang":
      return sitting.cards.length > 1
        ? choices("Three cards", [
          "Fold plain white paper in four. Hang one card in each outlined box.",
          ...(sitting.part === "lights" ? ["Then the room's lamps switch on and off by themselves, for about 15 minutes."] : []),
        ], say("yes", "They hang"), say("mat", "The mat covers the boxes"))
        : choices("Hang the card", [
          "Fold a sheet of plain white paper in four and hang it from the frame's top edge, over the outlined box. Can you see the box?",
          "If the mat (the border round the picture) covers it, hang the card on the mat there.",
        ], say("yes", "Yes, and the card hangs"), say("mat", "No, the mat covers it"));
    case "pad":
      return { ...padWords(sitting), kind: "pad", choices: [say("brighter", "Brighter"), say("dimmer", "Dimmer")] };
    case "colour":
      return choices("And its colour", ["Next to the card, the screen looks…"], say("same", "The same"),
        say("orange", "More orange"), say("blue", "More blue"), say("green", "Greener"), say("pink", "Pinker"));
    case "steady":
      return choices("One more look", [
        "The paper has shrunk to a patch, and the picture around it turns dark, then bright. Does the patch match the card both times?",
      ], say("yes", "Yes, both times"), say("no", "No, it changes"));
    case "all-off":
      return choices("Everything off", ["Every lamp is off. Can you still see the cards?"], say("yes", "Yes"), say("no", "No"));
    case "where":
      return { title: sitting.kind === "daylight" ? "Where does the daylight come from?" : lampOf(sitting), kind: "place",
        choices: [say("across", "Across the room"),
          ...(sitting.kind === "daylight" ? [] : [say("does-not-reach", "It doesn't reach this Frame")])],
        say: [sitting.kind === "daylight" ? "As you face the Frame."
          : "It is on by itself. Tap where it is, as you face the Frame."] };
    case "compare":
      return choices(sitting.kind === "daylight" ? "Daylight" : `${lampOf(sitting)}, at card ${sitting.card}`,
        [`Look at card ${sitting.card} now: the Frame marks it.`],
        say("same", "Same"), say("card", "The card is brighter"), say("screen", "The screen is brighter"));
    case "next":
      return choices(lampOf(sitting), [sitting.left.length === 0 ? "That was the last one. The matched lights together are next."
        : `${sitting.left.length} to go: ${sitting.left.join(", ")}.`],
      say("next", sitting.left.length === 0 ? "Go on" : "Next light"), say("undo", "Undo"));
    case "paper":
      return choices("Paper", ["Take the cards down. What should your photos look printed on?"],
        say("matte", "Matte"), say("canvas", "Canvas"), say("glossy", "Glossy"));
    case "print":
      return choices("Does it look like a print?", ["Your photos are back, with everything matched so far."],
        say("right", "Looks right"), say("off", "Something is off"));
    case "symptom":
      return choices("What is off?", [], say("blacks-glow", "Blacks glow"), say("too-bright", "Too bright"),
        say("too-dim", "Too dim"), say("wrong-colour", "Wrong colour"));
    case "white":
      return { title: "Whites", kind: "squares", choices: [say("none", "I can't tell any")],
        say: [`Row ${sitting.row + 1} of 4. Which is the last square, going right, you can still tell from the light around it?`] };
    case "lower":
      return choices("Deeper evenings", [
        `Turn the screen's own light down${samsung ? " (Brightness on this Samsung)" : ""} until the paper on the Frame matches the card.`,
      ], say("done", "They match"), say("cannot", "I can't get there"));
  }
}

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
