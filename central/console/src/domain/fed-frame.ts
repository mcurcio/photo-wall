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

/** A Frame as a sentence or a control says it: its name, or its bare id where it has none. */
export const frameLabel = (snapshot: object | null | undefined, frameId: string): string =>
  (snapshot as NamedFrames | null | undefined)?.inventory?.frames?.find(({ id }) => id === frameId)?.name || frameId;

/** A Frame as a control on a plan is named: "Frame Fireplace"; a name that says so already ("Frame 3") stays. */
export const frameSaid = (name: string): string => (/^Frame\b/.test(name) ? name : `Frame ${name}`);

/** Frames in one line, by name: "Fireplace, Hall". */
export const frameList = (snapshot: object | null | undefined, frameIds: readonly string[]): string =>
  frameIds.map((id) => frameLabel(snapshot, id)).join(", ");

export const frameOverview = (frameId: string): string => formatRoute({ section: "wall", id: frameId, tab: "overview" });

export function fedFrame(id: string, name: string): FedFrame {
  return { id, name, href: frameOverview(id), powerHref: formatRoute({ section: "wall", id, tab: "power" }) };
}
