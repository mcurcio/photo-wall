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

/** Every Frame's name by its id; a Frame without one says its id. */
export const frameNames = (snapshot: object | null): ReadonlyMap<string, string> =>
  new Map(((snapshot as NamedFrames | null)?.inventory?.frames ?? []).map(({ id, name }) => [id, name || `Frame ${id}`]));

export const frameOverview = (frameId: string): string => formatRoute({ section: "wall", id: frameId, tab: "overview" });

export function fedFrame(id: string, name: string): FedFrame {
  return { id, name, href: frameOverview(id), powerHref: formatRoute({ section: "wall", id, tab: "power" }) };
}
