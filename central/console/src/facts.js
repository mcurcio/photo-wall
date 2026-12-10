import { formatAge } from "./health.js";
import { clockTime } from "./timeWords.js";

/**
 * Facts with their truth kind (console DDD design rule 2, docs/operator-console-ddd.md §5):
 * the ONE value the fleet views render a fact through, and its one wording per kind.
 *
 *   set       Central's record, written by an operator or policy: "Bound to Frame x"
 *   reported  a node layer's report, with WHICH receipt it carries:
 *               latest  "<Layer> last reported <age> ago"            (a periodic report)
 *               first   "<Layer> reported <fact> · first received <age> ago" (one fact, once)
 *   claimed   a LAN claim Central accepted but cannot verify: "… (claimed at boot by
 *             <source>, unverified)", then, when Central serves a receipt, which one:
 *               latest  " · last claimed <age> ago"     (a claim repeated on every check-in)
 *               first   " · first received <age> ago"   (a claim sent once)
 *   derived   Central's own conclusion: "<conclusion> (Central's inference: <basis>)"
 *   planned   Central's Runtime projection of which Run is on top on a Frame, made before any
 *             media is checked (§35): "On top: <scene> · <origin> (Central's Runs; <basis>; the
 *             Panel is not observed)"; with nothing on top, "On top: nothing · no Run puts a
 *             layer on this Frame now (Central's Runs; the Panel is not observed)". It never
 *             carries an age: it is Central's projection at the read's own time.
 *   unknown   not observable, not served or not read: "Unknown: <why>"
 *
 * `fact()` never throws and never builds an unlabelled fact: a `reported` fact without its
 * source, receipt kind, receipt time or read time, a `claimed` one without its source (or
 * with a receipt time but no receipt kind), a `derived` one without its basis, a `planned`
 * one without its origin or basis, or any of them without its value, BECOMES `unknown`,
 * naming what is missing. Ages are Central's
 * read time minus Central's receipt time (R10): no browser or node clock is involved.
 *
 * @typedef {"set"|"reported"|"claimed"|"derived"|"planned"|"unknown"} FactKind
 * @typedef {{kind: FactKind, value: string|null, source: string|null,
 *            receipt: "latest"|"first"|null, age: number|null, basis: string|null,
 *            origin: string|null, why: string|null}} Fact
 */

const KINDS = new Set(["set", "reported", "claimed", "derived", "planned", "unknown"]);

const isText = (value) => typeof value === "string" && value !== "";
const isTime = (value) => typeof value === "number" && Number.isFinite(value);

/**
 * The console's word for each node producer owner Central serves (§3 glossary): the layer
 * a served `owner` or `cause_layer` names.
 */
export const LAYER_NAMES = Object.freeze({
  host_core: "Host Management",
  app_manager: "App Manager",
  app_effect_broker: "App Effect Broker",
  display_host: "Display Host",
  player_runtime: "Player app",
});

/** A served code in words: `node_offer_superseded` -> "node offer superseded". */
export const words = (value) => String(value ?? "unknown").replaceAll("_", " ");

/** "9f8e7d…": an app environment digest's handle. */
export const appHandle = (sha) => `${String(sha).slice(0, 6)}…`;

/** One of Central's times (epoch seconds) as a zoned clock time (timeWords.js), for display only. */
export const clock = (seconds) => clockTime(seconds);

function build(kind, { value = null, source = null, receipt = null, age = null, basis = null,
  origin = null, why = null }) {
  return Object.freeze({ kind, value, source, receipt, age, basis, origin, why });
}

const NOTHING_ON_TOP = "no Run puts a layer on this Frame now";

/**
 * The `planned` fact for a Frame with no visible Intent (§35): nothing on top. Its own
 * builder, so a Scene whose id is "nothing" can never read as an empty Frame.
 *
 * @returns {Fact}
 */
export function plannedNothing() {
  return build("planned", { origin: NOTHING_ON_TOP });
}

/** An `unknown` fact saying why. */
function unknown(why) {
  return build("unknown", { why: isText(why) ? why : "no reason given" });
}

/**
 * Build a Fact. `field` names the served field a receipt time comes from, so a missing one
 * reads "Unknown: <field> not served".
 *
 * @param {{kind: FactKind, value?: string|null, source?: string|null,
 *          receipt?: "latest"|"first", receivedAt?: number|null, readAt?: number|null,
 *          basis?: string|null, origin?: string|null, why?: string|null, field?: string}} spec
 * @returns {Fact}
 */
export function fact(spec) {
  const { kind, value = null, source = null, receipt = null, receivedAt = null, readAt = null,
    basis = null, origin = null, why = null, field = null } = spec ?? {};
  if (!KINDS.has(kind)) {
    return unknown(`the fact's kind is not named`);
  }
  if (kind === "unknown") {
    return unknown(why);
  }
  const named = isText(value) ? value : null;
  const age = isTime(receivedAt) && isTime(readAt) ? Math.max(0, readAt - receivedAt) : null;
  if (kind === "set") {
    return named === null ? unknown("the record's value is not served") : build("set", { value: named, age });
  }
  if (kind === "derived") {
    if (named === null) return unknown("the conclusion is not named");
    if (!isText(basis)) return unknown(`the basis for "${named}" is not named`);
    return build("derived", { value: named, basis });
  }
  if (kind === "planned") {
    if (named === null) return unknown("the top Run's Scene is not served");
    if (!isText(origin)) return unknown(`who started ${named} is not served`);
    if (!isText(basis)) return unknown(`what Central did not check for ${named} is not named`);
    return build("planned", { value: named, origin, basis });
  }
  if (kind === "claimed") {
    if (named === null) return unknown("the claim is not served");
    if (!isText(source)) return unknown(`who claimed "${named}" is not named`);
    if (age === null) return build("claimed", { value: named, source });
    if (receipt !== "latest" && receipt !== "first") {
      return unknown(`which receipt of "${named}" this is is not named`);
    }
    return build("claimed", { value: named, source, receipt, age });
  }
  // reported
  if (!isText(source)) return unknown("the reporting layer is not named");
  if (receipt !== "latest" && receipt !== "first") {
    return unknown(`which ${source} receipt this is is not named`);
  }
  if (receipt === "first" && named === null) return unknown(`what ${source} reported is not served`);
  if (!isTime(receivedAt)) return unknown(`${isText(field) ? field : `${source} receipt time`} not served`);
  if (!isTime(readAt)) return unknown("Central's read time is not served");
  return build("reported", { value: named, source, receipt, age });
}

/**
 * A reported fact's receipt alone ("first received 3 d ago", "last reported 4 s ago"), for the
 * one line that states a record's receipt above the facts that share it; null for any other
 * kind.
 *
 * @param {Fact} value
 * @returns {string|null}
 */
export function receiptText(value) {
  if (value?.kind !== "reported") return null;
  return `${value.receipt === "first" ? "first received" : "last reported"} ${formatAge(value.age)} ago`;
}

/**
 * The one wording of a Fact (§5 truth kinds). With `receipt: false`, a reported fact that
 * names its value omits its receipt, because a line above states it once for the whole record
 * (`receiptText`); every other wording is unchanged.
 *
 * @param {Fact} value
 * @param {{receipt?: boolean}} [options]
 * @returns {string}
 */
export function factText(value, { receipt = true } = {}) {
  switch (value?.kind) {
    case "set":
      return value.age === null ? value.value : `${value.value} · recorded ${formatAge(value.age)} ago`;
    case "reported":
      if (!receipt && value.value !== null) return `${value.source} reported ${value.value}`;
      if (value.receipt === "first") {
        return `${value.source} reported ${value.value} · first received ${formatAge(value.age)} ago`;
      }
      return `${value.source} last reported ${formatAge(value.age)} ago` +
        (value.value === null ? "" : ` · ${value.value}`);
    case "claimed":
      return `${value.value} (claimed at boot by ${value.source}, unverified)` +
        (value.age === null ? ""
          : ` · ${value.receipt === "latest" ? "last claimed" : "first received"} ${formatAge(value.age)} ago`);
    case "derived":
      return `${value.value} (Central's inference: ${value.basis})`;
    case "planned":
      return value.value === null
        ? `On top: nothing · ${value.origin} (Central's Runs; the Panel is not observed)`
        : `On top: ${value.value} · ${value.origin} (Central's Runs; ${value.basis}; the Panel is not observed)`;
    case "unknown":
      return `Unknown: ${value.why}`;
    default:
      return "Unknown: not a fact";
  }
}

/** What Central serves of its hub with each `bus_link` (node_bus_presence.py `HubState`), worded. */
const HUB_WORDS = {
  no_hub: "Central runs no hub",
  worker_stopped: "Central's worker is not running",
  unreachable: "Central cannot reach its hub",
};

/**
 * The Node API link fact (E3d presence; leaf state only): whether Central's hub holds this Node's
 * leaf, from a read's served `bus_link` ({linked, changed_at, hub}; `changed_at` Central's clock)
 * and that read's `read_at`. The hub's state first: hub "no_hub" → unknown "Central runs no hub";
 * "worker_stopped" → unknown "Central's worker is not running"; "unreachable" → unknown "Central
 * cannot reach its hub"; any other value but "reachable" → unknown "the hub's state is not served".
 * Then derived "linked for <age>" / "not linked for <age>" (Central's inference: Central's hub holds
 * / does not hold this Node's leaf), aged from `changed_at`, or unknown "Central's hub has not
 * looked for this Node yet". Rendered under the label "Node API link". Never throws; it informs and
 * never gates.
 *
 * @param {{linked: boolean|null, changed_at: number|null, hub: "no_hub"|"worker_stopped"|"unreachable"|"reachable"}|null|undefined} busLink
 * @param {number|null|undefined} readAt
 * @returns {Fact}
 */
export function busLinkFact(busLink, readAt) {
  const state = busLinkState(busLink, readAt);
  if ("unknown" in state) return unknown(state.unknown);
  return state.linked
    ? fact({ kind: "derived", value: `linked for ${state.age}`, basis: "Central's hub holds this Node's leaf" })
    : fact({ kind: "derived", value: `not linked for ${state.age}`, basis: "Central's hub does not hold this Node's leaf" });
}

/**
 * The one judgement of a Node's bus link that {@link busLinkFact} words (and domain/bus-link.ts
 * `piConnection` words for the Pi page): whether Central's hub holds the Node's leaf and for how
 * long, or why that cannot be told.
 *
 * @param {{linked: boolean|null, changed_at: number|null, hub: string}|null|undefined} busLink
 * @param {number|null|undefined} readAt
 * @returns {{linked: boolean, age: string}|{unknown: string}}
 */
export function busLinkState(busLink, readAt) {
  if (typeof busLink !== "object" || busLink === null) return { unknown: "the Node API link is not served" };
  const { linked, changed_at: changedAt, hub } = busLink;
  if (Object.hasOwn(HUB_WORDS, hub)) return { unknown: HUB_WORDS[hub] };
  if (hub !== "reachable") return { unknown: "the hub's state is not served" };
  if (!isTime(readAt)) return { unknown: "Central's read time is not served" };
  if (typeof linked !== "boolean" || !isTime(changedAt)) return { unknown: "Central's hub has not looked for this Node yet" };
  return { linked, age: formatAge(Math.max(0, readAt - changedAt)) };
}
