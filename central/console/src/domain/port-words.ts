/**
 * One HDMI port in words (decision 0038, step 5): what is plugged into it, the Frame it feeds, and why
 * nothing is drawn there. Which explanation it is, of all the Node's layers hold, is Central's answer
 * (`no_picture`: contracts/fault_order.py); each reason's words are an exhaustive `Record` over the
 * generated contract. Pure.
 */
import type { NeedsYou, NodeLayerView, PlayerReason, PortConnection, PortLayerView, PortReason } from "../generated/contract.ts";
import type { LayerSay } from "../patterns/layer-status.tsx";
import { dayLabel, minuteTime } from "../timeWords.js";
import { setTime } from "./display-words.ts";
import { type FedFrame, frameSaid } from "./fed-frame.ts";
import { CANT_TELL, type LayerWords, SEE_NODE } from "./layer-words.ts";
import { badSeverity } from "./need-severity.ts";
import { unknownWhy } from "./node-words.ts";

export const PORT_WORDS: Record<PortConnection, string> = {
  connected: "Connected",
  disconnected: "Disconnected",
  cant_tell: CANT_TELL,
};

/** The Node is well and says nothing of the port: which of its parts stopped is the Node's own to say. */
const NOT_TOLD = { never: "The Node has not said anything about this port yet.", now: "The Node cannot say what is on this port now." };

/** Why, after "No picture since 14:25, by the Node's clock: "; where to look at once, and what to do if it stays. */
interface Reason { why: string; see?: "central"; then?: Then }
/** The next sentence, ending in the link to where it is done; `at: "frame"` is the Frame the port feeds, and
 * its link reads "See <its name>". */
interface Then { text: string; at: "player" | "central" | "frame"; link: string }

const RESTART_IF_IT_STAYS: Then = { text: "If this stays, restart the Player.", at: "player", link: "See Player" };
const SEE_PLAYER: Reason = { why: "see Player." };
/** A Frame is placed here and the Node states none: it has not received or taken that word from Central. */
const UNTOLD: Reason = { why: "the Node has not been told which Frame is here.", see: "central" };

/** The port's own reason; null: another line already says it ("No Frame is placed here", while the port
 * feeds none: `UNTOLD` words it while one is placed here and the Node has not been told). */
const PORT_REASONS: Record<PortReason, Reason | null> = {
  off_on_purpose: { why: "it is off on purpose." },
  no_frame_placed: null,
  no_player: { why: "the Player has not reached this port.", then: RESTART_IF_IT_STAYS },
};

/** The Player's reason for the Frame on the port (player/frame_black.py). */
const PLAYER_REASONS: Record<PlayerReason, Reason> = {
  no_plan: { why: "the Player has no plan from Central.", see: "central" },
  // Central may read Working: the time comes over the Player's own connection to it.
  no_time: { why: "the Player has no time from Central, so it cannot start the show.",
    then: { ...RESTART_IF_IT_STAYS, text: `It gets the time when it connects to Central. ${RESTART_IF_IT_STAYS.text}` } },
  photo_not_arrived: { why: "the photo has not arrived.",
    then: { text: "It comes from Central. If this stays,", at: "central", link: "see Central" } },
  photo_cannot_be_drawn: { why: "the Player could not draw the photo.", then: RESTART_IF_IT_STAYS },
  waiting_to_start: { why: "the Player is waiting for Central to start the photo." },
  no_photo_for_it: { why: "there is no photo for this Frame.",
    then: { text: "Choose its photos in its Scene.", at: "frame", link: "See" } },
  player_cannot_draw: SEE_PLAYER,
};

/** Beside the port's time, for whoever compares it with the Frame's: two clocks, two facts. */
export const FRAMES_OWN_TIME = "A Frame's own time is when Central first recorded it, so it can be a little later.";

export interface PortContext {
  needs: readonly NeedsYou[];
  /** The Frame placed on it; null: none. */
  feeds: FedFrame | null;
  node: NodeLayerView;
  /** The Wall, where a Frame is chosen to connect. */
  wallHref: string;
  centralHref: string;
  /** This page's Player. */
  playerHref: string;
  /** Central's read time: only whether the Node's time needs its day; never subtracted from it. */
  now: number | null;
}

export function portSays(port: PortLayerView, context: PortContext): LayerWords {
  const { feeds, needs } = context;
  const listed = port.state === "disconnected" ? badSeverity(needs, "port", port.state, port.output_id) : "unknown";
  const dropsWhenOff = port.meant_off && port.display.drops_signal_when_off;
  const says: (LayerSay | null)[] = [
    port.state === "cant_tell" ? unknownWhy(context.node, port.since !== null, NOT_TOLD) : null,
    port.state !== "disconnected" || feeds === null ? null
      : listed !== "unknown" ? { text: "Check the cable at both ends, and that the display has power." }
        : dropsWhenOff ? { text: "This display also does this when it is switched off." } : null,
    feeds === null
      ? { text: "No Frame is placed here.", links: [{ text: CONNECT_FROM_A_FRAME, href: context.wallHref, onward: true }] }
      : { text: "Feeds", links: [{ text: frameSaid(feeds.name), href: feeds.href }] },
    ...noPicture(port, context),
  ];
  return {
    chips: [{ severity: port.state === "connected" ? "ok" : listed, label: PORT_WORDS[port.state] }],
    receipt: port.picture_size === null ? undefined : `${port.picture_size[0]} × ${port.picture_size[1]}`,
    says: says.filter((say) => say !== null),
  };
}

/** A port's way to a Frame (DL P1): the binding is changed on the Frame's page alone. */
export const CONNECT_FROM_A_FRAME = "Connect it from a Frame's Hardware tab";

/** " since 14:25, by the Node's clock": since when the port has had no picture, whatever the reason now; with
 * its day when that is not today's. Empty where the Node gives none. */
function since(at: string | null | undefined, now: number | null): string {
  if (at == null) return "";
  const instant = setTime(at);
  const today = now !== null && dayLabel(instant) === dayLabel(now);
  return ` since ${today ? "" : `${dayLabel(instant)} `}${minuteTime(instant)}, by the Node's clock`;
}

/** Why nothing is drawn, since when and what to do; none when something is, or when another line says it. */
function noPicture({ no_picture: none }: PortLayerView, context: PortContext): LayerSay[] {
  if (none === null) return [];
  const dark = `No picture${since(none.since, context.now)}`;
  if (none.reason === null) return [{ text: `${dark}, and nothing on the Node says why.` }];
  // Never the reason Central serves: the Display's own line says its (contracts/fault_order.py `nothing_drawn`).
  if (none.layer === "display") return [];
  if (none.layer === "node") return [SEE_NODE];
  const { feeds } = context;
  const reason = none.layer === "player" ? SEE_PLAYER
    : none.layer === "frame" ? PLAYER_REASONS[none.reason as PlayerReason]
      : none.reason === "no_frame_placed" && feeds !== null ? UNTOLD : PORT_REASONS[none.reason as PortReason];
  if (reason === null) return [];
  const { why, see, then } = reason;
  const href = { player: context.playerHref, central: context.centralHref };
  const next = then === undefined ? null : then.at !== "frame" ? { text: then.link, href: href[then.at] }
    : feeds === null ? null : { text: `${then.link} ${frameSaid(feeds.name)}`, href: feeds.href };
  return [
    { text: `${dark}: ${why}`, links: see === undefined ? undefined : [{ text: "See Central", href: href[see], onward: true }] },
    ...(then === undefined || next === null ? [] : [{ text: then.text, links: [{ ...next, onward: true }] }]),
  ];
}
