import { formatRoute } from "../routes.js";

/**
 * A Frame as Hardware and a Node's page name it: its name and its pages (the Wall's). Neither says how
 * the Frame is: that is the Frame's own page's (decision 0038).
 */
export interface FedFrame {
  id: string;
  name: string;
  /** Its Overview. */
  href: string;
  /** Its Power tab, where its Display is tested. */
  powerHref: string;
}

interface NamedFrames { inventory?: { frames?: readonly { id: string; name?: string | null }[] } }

/** What a Frame Central does not list is called. Every Frame it lists has a name, and an id is never shown in
 * place of one (decision 0064): "1" reads as another Frame. */
export const UNKNOWN_FRAME = "Unknown Frame";

/** Every Frame's name by its id. */
export const frameNames = (snapshot: object | null | undefined): ReadonlyMap<string, string> =>
  new Map(((snapshot as NamedFrames | null | undefined)?.inventory?.frames ?? []).map(({ id, name }) => [id, name || UNKNOWN_FRAME]));

/** What a Frame is called, everywhere the console names one. */
export const frameLabel = (snapshot: object | null | undefined, frameId: string): string =>
  frameNames(snapshot).get(frameId) ?? UNKNOWN_FRAME;

/** A Frame where a Node could be meant too: "Frame Fireplace"; a name that says so already ("Frame 3") stays.
 * With `nodeSaid`, the rule of contracts/node_names.py. */
export const frameSaid = (name: string): string => (/\bFrame\b/.test(name) ? name : `Frame ${name}`);

/** A Node where a Frame could be meant too: "Node Fireplace"; a name that says so already ("Hall Node") stays. */
export const nodeSaid = (name: string): string => (/\bNode\b/.test(name) ? name : `Node ${name}`);

/** Frames in one line, by name: "Fireplace, Hall". */
export const frameList = (snapshot: object | null | undefined, frameIds: readonly string[]): string =>
  frameIds.map((id) => frameLabel(snapshot, id)).join(", ");

export const frameOverview = (frameId: string): string => formatRoute({ section: "wall", id: frameId, tab: "overview" });

export function fedFrame(id: string, name: string): FedFrame {
  return { id, name, href: frameOverview(id), powerHref: formatRoute({ section: "wall", id, tab: "power" }) };
}
