/**
 * The Display on a port in words (decision 0038, step 5): its own last answer. It is asked only around
 * a power change, so its state is always said with when that was. Pure.
 */
import type { DisplayLayerView, DisplayWord, NeedsYou, PortLayerView, PowerResult } from "../generated/contract.ts";
import { sinceTime } from "../timeWords.js";
import type { FedFrame } from "./fed-frame.ts";
import { CANT_TELL, CANT_TELL_CHIP, type LayerWords } from "./layer-words.ts";
import { badSeverity } from "./need-severity.ts";

export const DISPLAY_WORDS: Record<DisplayWord, string> = {
  on: "On",
  off: "Off",
  another_input: "On another input",
  not_responding: "Not responding",
  cant_tell: CANT_TELL,
};

/** What came of its last power change. */
export const POWER_CHANGE_WORDS: Record<PowerResult, string> = {
  confirmed: "confirmed",
  "signal-stopped": "the picture signal was stopped or started",
  "did-not-answer": "nothing confirmed it",
  "not-supported": "this display has no way to be switched",
  "another-input": "left on, because it was on another input",
};

/** The display's own name ("MNN"), or its maker and product; undefined while none was seen. */
export function displayName({ identity }: DisplayLayerView): string | undefined {
  if (identity === null) return undefined;
  return identity.name !== "" ? identity.name : `${identity.maker} ${identity.product}`;
}

/** A set time as the Node states it ("2026-12-10T07:00:00Z"), in epoch seconds: shown, never compared
 * with Central's clock, so it always carries its day. */
export const setTime = (at: string): number => Date.parse(at) / 1000;

const NOT_ASKED = "This display has not been asked yet: it is, when its power next changes.";

/** When it was last asked: its last answer, or, for one that did not answer, when Central heard so. */
function lastAsked({ state, last_answered: answered, since }: DisplayLayerView): string | undefined {
  const at = state === "not_responding" ? since : answered === null ? null : setTime(answered);
  return at === null ? undefined : `when last asked, ${sinceTime(at)}`;
}

/** It was to turn off and nothing said that it did, whatever it says of itself now. Not "it did not answer": an external
 * controller's display was never asked (decision 0065). */
const DID_NOT_ANSWER = "Nothing confirmed that it turned off.";

interface DisplayContext { feeds: FedFrame | null; needs: readonly NeedsYou[] }

const testLink = (feeds: FedFrame | null) =>
  (feeds === null ? undefined : [{ text: "Test its power", href: feeds.powerHref, onward: true }]);

export function displaySays(port: PortLayerView, context: DisplayContext): LayerWords {
  const said = byItsWord(port, context);
  return port.meant_off && port.display.last_power_change === "did-not-answer"
    ? { ...said, says: [{ text: DID_NOT_ANSWER, links: testLink(context.feeds) }] } : said;
}

function byItsWord(port: PortLayerView, { feeds, needs }: DisplayContext): LayerWords {
  const { display } = port;
  const severity = badSeverity(needs, "display", display.state, port.output_id);
  const needed = severity !== "unknown";
  const test = testLink(feeds);
  const words = (chip: LayerWords["chips"][number], say: string | null, links?: typeof test): LayerWords =>
    ({ chips: [chip], receipt: lastAsked(display), says: say === null ? [] : [{ text: say, links }] });
  const bad = { severity, label: DISPLAY_WORDS[display.state] };
  switch (display.state) {
    case "on": return words({ severity: "ok", label: DISPLAY_WORDS.on }, null);
    case "off":
      return needed ? words(bad, "Photo Wall wants it on. Switch it on with its own button or remote.", test)
        : words({ severity: port.meant_off ? "ok" : "unknown", label: DISPLAY_WORDS.off }, null);
    case "another_input":
      return words(bad, needed ? "Choose this Node's input with the display's own remote."
        : port.meant_off ? "It was left on, because it shows something else." : null);
    case "not_responding":
      return words(bad, needed ? "It has answered before. Check that it has power, then test it." : null, test);
    case "cant_tell":
      // On a port with no cable, or one nobody speaks for, the port says why.
      return { chips: [CANT_TELL_CHIP], says: port.state === "connected"
        ? [{ text: display.last_power_change === null ? NOT_ASKED : "This display has no way to say whether it is on." }] : [] };
  }
}
