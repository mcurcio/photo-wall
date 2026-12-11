/**
 * One HDMI port in words (decision 0038, step 5): what is plugged into it, the Frame it feeds, and why
 * nothing is drawn there. Which explanation it is, of all the Node's layers hold, is Central's answer
 * (`no_picture`: contracts/fault_order.py); each reason's words are an exhaustive `Record` over the
 * generated contract. Pure.
 */
import type { NeedsYou, NodeLayerView, PlayerReason, PortConnection, PortLayerView, PortReason } from "../generated/contract.ts";
import type { LayerSay } from "../patterns/layer-status.tsx";
import type { FedFrame } from "./fed-frame.ts";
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

const SEE_PLAYER = "No picture: see Player.";

/** The port's own reason; null: another line already says it. */
const PORT_REASONS: Record<PortReason, string | null> = {
  off_on_purpose: "No picture: it is off on purpose.",
  no_frame_placed: null,
  no_player: "No picture: the Player has not reached this port.",
};

/** The Player's reason for the Frame on the port, and whether Central is the one to look at. */
const PLAYER_REASONS: Record<PlayerReason, { text: string; central?: true }> = {
  no_plan: { text: "No picture: the Player has no plan from Central.", central: true },
  no_time: { text: "No picture: the Player has no time from Central, so it cannot start the show.", central: true },
  photo_not_arrived: { text: "No picture: the photo has not arrived." },
  photo_cannot_be_drawn: { text: "No picture: the Player could not draw the photo." },
  waiting_to_start: { text: "No picture: the Player is waiting for Central to start the photo." },
  no_photo_for_it: { text: "No picture: there is no photo for this Frame." },
  player_cannot_draw: { text: SEE_PLAYER },
};

const NOBODY_SAYS = "No picture, and nothing on the Node says why.";

export interface PortContext {
  needs: readonly NeedsYou[];
  /** The Frame placed on it; null: none. */
  feeds: FedFrame | null;
  node: NodeLayerView;
  /** The Wall, where a Frame is chosen to connect. */
  wallHref: string;
  centralHref: string;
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
      : { text: "Feeds", links: [{ text: feeds.name, href: feeds.href }] },
    noPicture(port, context),
  ];
  return {
    chips: [{ severity: port.state === "connected" ? "ok" : listed, label: PORT_WORDS[port.state] }],
    receipt: port.picture_size === null ? undefined : `${port.picture_size[0]} × ${port.picture_size[1]}`,
    says: says.filter((say) => say !== null),
  };
}

/** A port's way to a Frame (DL P1): the binding is changed on the Frame's page alone. */
export const CONNECT_FROM_A_FRAME = "Connect it from a Frame's Hardware tab";

/** The one line on why nothing is drawn; null when something is, or when another line says it. */
function noPicture({ no_picture: why }: PortLayerView, { centralHref }: PortContext): LayerSay | null {
  if (why === null) return null;
  if (why.reason === null) return { text: NOBODY_SAYS };
  switch (why.layer) {
    case "player": return { text: SEE_PLAYER };
    case "frame": {
      const { text, central = false } = PLAYER_REASONS[why.reason as PlayerReason];
      return { text, links: central ? [{ text: "See Central", href: centralHref, onward: true }] : undefined };
    }
    case "port": {
      const text = PORT_REASONS[why.reason as PortReason];
      return text === null ? null : { text };
    }
    // Neither is ever the reason Central serves (contracts/fault_order.py `nothing_drawn`).
    case "node": return SEE_NODE;
    case "display": return null;
  }
}
