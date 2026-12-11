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

export const frameOverview = (frameId: string): string => formatRoute({ section: "wall", id: frameId, tab: "overview" });

export function fedFrame(id: string, name: string): FedFrame {
  return { id, name, href: frameOverview(id), powerHref: formatRoute({ section: "wall", id, tab: "power" }) };
}
