import { FRAME_ID_PATTERN } from "./frameIds.js";

/**
 * The console's hash routes (flow design §6): pure parsing and formatting, no React.
 *
 * A Route names one sidebar section and, for some sections, an instance within it:
 *
 *   #/now                          {section: "now"}
 *   #/now/show/<step>              {section: "now", flow: "show", step}
 *   #/now/show/<step>?target=<frame-id>  Show now with that one Frame chosen ("Show now here…")
 *   #/never-show                   {section: "never-show"} the Never show list
 *   #/scenes/new/<step>            {section: "scenes", flow: "new", step}
 *   #/scenes/new/<step>?target=<frame-id>  new Scene with an initial Frame selection
 *   #/scenes/<id>/edit/<step>      {section: "scenes", id, flow: "edit", step}
 *   #/sources/new/<step>           {section: "sources", flow: "new", step}
 *   #/schedule/new/<step>          {section: "schedule", flow: "new", step}
 *   #/schedule/<id>/edit/<step>    {section: "schedule", id, flow: "edit", step}
 *   #/wall/layout                  {section: "wall", mode: "layout"} Edit layout (console DDD §61)
 *   #/wall/frames/<id>/<tab>       {section: "wall", id, tab} one Frame's page at a tab
 *   #/wall/frames/<id>             {section: "wall", id, tab: "overview"}: a Frame route with
 *                                  no tab opens Overview; never formatted
 *   #/hardware                     {section: "hardware"} Central's own state, and every Node
 *   #/hardware/<device-id>         {section: "hardware", id} one Node's page
 *   #/hardware/<device-id>/<part>  {section: "hardware", id, part}: the Node's page at that part
 *   #/releases/update/<tag>        {section: "releases", flow: "update", id} Update the wall
 *   #/releases/update/<tag>/skip/<player-id>[/<player-id>…]  … with the Players the operator
 *                                  skipped in Keep's plan (Part E §25a)
 *   #/<section>                    {section} for every section
 *
 * Steps are the flows' own ids (beads 2-5); any non-empty segment parses. Tabs are the
 * Frame page's keys. Ids and steps are URI-encoded, so an id may hold any text.
 * Anything else parses to null, which the shell replaces with the landing route.
 *
 * `formatRoute` is the inverse: for every Route `r` it accepts,
 * `sameRoute(parseRoute(formatRoute(r)), r)` holds, and it throws for a value that is
 * not a Route, so a caller's mistake cannot write an unparseable hash.
 *
 * @typedef {"home"|"now"|"scenes"|"schedule"|"sources"|"never-show"|"wall"|"hardware"|"releases"|"photo-library"|"photo-fit"|"house"|"lights"|"home-assistant"|"paper-profiles"|"notifications"|"people-and-access"} Section
 * @typedef {"new"|"edit"|"show"|"update"} Flow
 * @typedef {"overview"|"position"|"lighting"|"picture"|"power"|"hardware"} Tab
 * @typedef {"layout"} Mode
 * @typedef {"node"|"player"|string} Part   "node", "player", or a port's id ("HDMI-A-1"); one the page
 *                                  does not draw opens it at its top
 * @typedef {{section: Section, id?: string, flow?: Flow, step?: string, tab?: Tab,
 *            mode?: Mode, part?: Part, initialTarget?: string, skipped?: string[]}} Route
 *   `skipped` is the Players an Update the wall journey must never reboot, in the order the operator skipped them, none repeated (its URL holds
 *   only the operator's choices, never progress: Part E §25a). An empty `skipped` is the same
 *   route as none.
 */

/**
 * The API identifier rule: contracts/models.py `IDENTIFIER_PATTERN` (Scene, Program,
 * Source and Frame ids are path parameters under it). A pytest pins the two equal, so
 * there is one rule; authoring.js reads it from here.
 */
export const IDENTIFIER_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;

/**
 * How a notice names the record a route's id points at: "<noun> <id>" when the id is one
 * Central could store (`IDENTIFIER_PATTERN`), otherwise "an unknown <noun>". A typed URL
 * may hold any text, and a notice never echoes it. `start` capitalises it to open a
 * sentence.
 *
 * @param {string} noun "Scene", "Frame"
 * @param {string} id
 * @param {{start?: boolean}} [options]
 * @returns {string}
 */
export function routeIdName(noun, id, { start = false } = {}) {
  if (IDENTIFIER_PATTERN.test(id)) {
    return `${noun} ${id}`;
  }
  return `${start ? "An" : "an"} unknown ${noun}`;
}

/** Every section, in sidebar order (Home; then console DDD §48: Frames, Show, Fleet, Settings). */
export const SECTIONS = Object.freeze([
  "home",
  "wall",
  "now",
  "scenes",
  "schedule",
  "sources",
  "never-show",
  "hardware",
  "releases",
  "photo-library",
  "photo-fit",
  "house",
  "lights",
  "home-assistant",
  "paper-profiles",
  "notifications",
  "people-and-access",
]);

/** The Frame page's tabs, in their order (pages/frame-page.tsx). */
export const TABS = Object.freeze(["overview", "position", "lighting", "picture", "power", "hardware"]);

/** The tab a Frame page opens on when nothing names one. */
export const DEFAULT_TAB = "overview";

// The Wall's modes (`#/wall/<mode>`): Edit layout only.
const WALL_MODES = new Set(["layout"]);

// The sections whose flow starts at `#/<section>/new/<step>`.
const NEW_FLOWS = new Set(["scenes", "sources", "schedule"]);

/** The one query a route takes, `?target=<frame-id>`: the Frame a new Scene, or Show now, starts with. */
function targetOf(query) {
  const params = new URLSearchParams(query);
  const targets = params.getAll("target");
  return [...params].length === 1 && targets.length === 1 && FRAME_ID_PATTERN.test(targets[0]) ? targets[0] : null;
}

/** Whether a route may carry `initialTarget`: a new Scene's flow, or the Show now flow. */
const takesTarget = (section, flow) => (section === "scenes" && flow === "new") || (section === "now" && flow === "show");

const KEYS = ["section", "id", "flow", "step", "tab", "mode", "part", "initialTarget", "skipped"];

/**
 * Parse a location hash (with or without its leading "#") into a Route, or null.
 *
 * @param {string} hash
 * @returns {Route|null}
 */
export function parseRoute(hash) {
  if (typeof hash !== "string") {
    return null;
  }
  const rawPath = hash.startsWith("#") ? hash.slice(1) : hash;
  const queryAt = rawPath.indexOf("?");
  const path = queryAt < 0 ? rawPath : rawPath.slice(0, queryAt);
  const query = queryAt < 0 ? "" : rawPath.slice(queryAt + 1);
  if (queryAt >= 0 && query === "") return null;
  if (!path.startsWith("/")) {
    return null;
  }
  let parts;
  try {
    // Split before decoding, so an encoded "/" stays inside its segment.
    parts = path.slice(1).split("/").map(decodeURIComponent);
  } catch {
    return null; // a malformed escape
  }
  if (parts.some((part) => part === "")) {
    return null;
  }
  const [section, ...rest] = parts;
  if (!SECTIONS.includes(section)) {
    return null;
  }
  if (rest.length === 0) {
    return query === "" ? { section } : null;
  }
  if (query !== "" && !(rest.length === 2 && takesTarget(section, rest[0]))) {
    return null;
  }
  if (section === "wall" && rest.length === 1 && WALL_MODES.has(rest[0])) {
    return { section, mode: rest[0] };
  }
  if (section === "wall" && rest.length === 2 && rest[0] === "frames") {
    return { section, id: rest[1], tab: DEFAULT_TAB };
  }
  if (section === "wall" && rest.length === 3 && rest[0] === "frames" && TABS.includes(rest[2])) {
    return { section, id: rest[1], tab: rest[2] };
  }
  if (section === "hardware" && rest.length === 1) {
    return { section, id: rest[0] };
  }
  if (section === "hardware" && rest.length === 2) {
    return { section, id: rest[0], part: rest[1] };
  }
  if (section === "releases" && rest[0] === "update" && rest.length >= 2) {
    return updateRoute(rest[1], rest.slice(2));
  }
  if (rest.length === 2 && ((section === "now" && rest[0] === "show") || (NEW_FLOWS.has(section) && rest[0] === "new"))) {
    const route = { section, flow: rest[0], step: rest[1] };
    if (query === "") return route;
    const target = targetOf(query);
    return target === null ? null : { ...route, initialTarget: target };
  }
  if ((section === "scenes" || section === "sources" || section === "schedule") && rest.length === 3 && rest[1] === "edit") {
    return { section, id: rest[0], flow: "edit", step: rest[2] };
  }
  return null;
}

/** An Update the wall route from its tag and the segments after it, or null. */
function updateRoute(id, tail) {
  const route = { section: "releases", flow: "update", id };
  if (tail.length === 0) return route;
  const skipped = tail.slice(1);
  if (tail[0] !== "skip" || skipped.length === 0 || new Set(skipped).size !== skipped.length) return null;
  return { ...route, skipped };
}

/**
 * Format a Route as a location hash ("#/…"). Throws if `route` is not a Route.
 *
 * @param {Route} route
 * @returns {string}
 */
export function formatRoute(route) {
  const { section, id, flow, step, tab, mode, part, initialTarget, skipped } = route ?? {};
  if (initialTarget !== undefined &&
      (!takesTarget(section, flow) || tab !== undefined ||
        !FRAME_ID_PATTERN.test(initialTarget))) {
    throw new Error(`not a console route: ${JSON.stringify(route)}`);
  }
  let parts;
  if (mode !== undefined) {
    parts = [section, mode];
  } else if (tab !== undefined) {
    parts = [section, "frames", id, tab];
  } else if (flow === "edit") {
    parts = [section, id, "edit", step];
  } else if (flow === "update") {
    parts = [section, "update", id,
      ...(Array.isArray(skipped) && skipped.length > 0 ? ["skip", ...skipped] : [])];
  } else if (flow !== undefined) {
    parts = [section, flow, step];
  } else if (part !== undefined) {
    parts = [section, id, part];
  } else if (id !== undefined) {
    parts = [section, id];
  } else {
    parts = [section];
  }
  const path =
    "#/" + parts.map((part) => encodeURIComponent(typeof part === "string" ? part : "")).join("/");
  const query = initialTarget !== undefined ? `target=${encodeURIComponent(initialTarget)}` : null;
  const hash = query === null ? path : `${path}?${query}`;
  const parsed = parseRoute(hash);
  if (parsed === null || !sameRoute(parsed, route)) {
    throw new Error(`not a console route: ${JSON.stringify(route)}`);
  }
  return hash;
}

/** A new Scene route whose fresh draft starts with this Frame explicitly selected. */
export function sceneCreationRoute(frameId) {
  if (typeof frameId !== "string" || !FRAME_ID_PATTERN.test(frameId)) {
    throw new Error(`not a Frame identifier: ${String(frameId)}`);
  }
  return { section: "scenes", flow: "new", step: "kind", initialTarget: frameId };
}

/**
 * Where the console opens and an unknown route lands: always Home (decision 0036). With no Frame
 * Home itself says the first step, so the landing never depends on state.
 *
 * @returns {Route}
 */
export function landingRoute() {
  return { section: "home" };
}

/**
 * Whether two Routes name the same place (absent keys and undefined are the same).
 *
 * @param {Route|null} a
 * @param {Route|null} b
 * @returns {boolean}
 */
export function sameRoute(a, b) {
  if (a == null || b == null) {
    return a == b;
  }
  const extra = Object.keys(b).filter((key) => !KEYS.includes(key) && b[key] !== undefined);
  return extra.length === 0 && KEYS.every((key) => sameValue(a[key], b[key]));
}

// A list key (`skipped`) compares element by element, and an empty list is the same as none.
function sameValue(x, y) {
  if (!Array.isArray(x) && !Array.isArray(y)) return x === y;
  const [xs, ys] = [x ?? [], y ?? []];
  return Array.isArray(xs) && Array.isArray(ys) && xs.length === ys.length && xs.every((item, at) => item === ys[at]);
}

/**
 * A primary click with no modifier: a link followed in this tab, not opened in another.
 * Only such a click should move this tab's focus or prepare its next page.
 *
 * @param {{button: number, metaKey: boolean, ctrlKey: boolean, shiftKey: boolean,
 *          altKey: boolean}} event
 * @returns {boolean}
 */
export function isPlainClick(event) {
  return (
    event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey
  );
}
