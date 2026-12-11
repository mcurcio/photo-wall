import { fact, factText, LAYER_NAMES, words } from "./facts.js";
import { formatAge, gigabytes, shortfall } from "./health.js";
import { playersByDevice } from "./players.js";
import { formatRoute } from "./routes.js";

/**
 * Host health (console DDD §62-§63): the ONE classifier of the fleet host read (G12,
 * fleetHosts.js). It puts each box in exactly one state, words every value as a fact
 * (facts.js), and judges bands only from Central's served numbers: the console holds no
 * default threshold and no default silence limit. Every age is Central's read time minus
 * Central's receipt time, through `fact()` (R10).
 *
 * The host's metrics and facts are what its line states (decision 0034): it puts its metrics only
 * when a band, a flag, a count or the set of metrics changes, so a receipt's age alone is how long
 * the values have stood, never silence. Silence is both: Central's hub, reachable, does not hold
 * the box's leaf (`bus_link`), and the newest receipt is older than the limit (one clock: Central's
 * read time and its receipt both the database's).
 *
 * States, checked in this order:
 *   not_read   the box is absent from the read
 *   never      its host line states no metrics
 *   silent     off Central's reachable hub, and the newest receipt older than the limit
 *   reporting  otherwise (a hub whose state is unknown judges no silence)
 * Bands are judged only while `reporting`. On `silent` the values read "at last report",
 * unbanded. Without a served limit no box is judged silent.
 *
 * @typedef {"not_read"|"never"|"silent"|"reporting"} HostState
 * @typedef {"alarm"|"notice"|"unknown"|"ok"} HostSeverity
 * @typedef {{name: string, group: string, label: string, fact: import("./facts.js").Fact,
 *            band: HostSeverity|null, suffix?: string, words?: string, brief?: string}} HostItem
 *   `words` is the item's incident wording when it differs from its fact's value (the
 *   throttling words, lower-cased mid-sentence); `brief` the Status chip's shorter one
 *   ("Host Management silent 3 min"). hostWords() reads them.
 * @typedef {{state: HostState, items: HostItem[],
 *            worst: {fact: import("./facts.js").Fact, severity: HostSeverity, item: HostItem}|null,
 *            severity: HostSeverity}} HostHealth
 * @typedef {{key: string, deviceId: string, name: string, frames: string[], hardwareHref: string,
 *            severity: "alarm"|"unknown", state: HostState, words: string, text: string}} HostIncident
 */

const HOST = LAYER_NAMES.host_core;

/**
 * One box's entry in a fleet host read, or null when the read does not list it (not read, or
 * a box Central omits: retired or revoked). Pure, and here rather than in fleetHosts.js (the
 * polling hook, which reaches the write primitive), so the classifier's import closure holds
 * models only (G1, enforced by tests/test_console_routes_r4.py).
 *
 * @param {object|null} read the served G12 document
 * @param {string} deviceId
 * @returns {object|null}
 */
export function hostRow(read, deviceId) {
  return (read?.devices ?? []).find((device) => device?.device_id === deviceId) ?? null;
}


/** The firmware's throttle flags (§63) a Throttling item reads: its words when set. */
const FLAG = (when, word) => Object.freeze({ when, word });
const THROTTLE_FLAGS = Object.freeze({
  throttled_now: FLAG("now", "Throttled now"),
  under_voltage_now: FLAG("now", "Under-voltage now"),
  frequency_capped_now: FLAG("now", "Frequency capped now"),
  soft_temperature_limit_now: FLAG("now", "Soft temperature limit now"),
  under_voltage_occurred: FLAG("occurred", "under-voltage"),
  frequency_capped_occurred: FLAG("occurred", "frequency capping"),
  throttled_occurred: FLAG("occurred", "throttling"),
  soft_temperature_limit_occurred: FLAG("occurred", "soft temperature limit"),
});

// The base boot stages in boot order (contracts/node_host_facts.py BOOT_STAGES) and the unit
// that runs each (appliance/systemd): bound to the contracts by tests/test_console_host_health.py.
// No row cap is applied here: every reported failed unit and every non-zero kill is shown.
export const BOOT_STAGES = Object.freeze(["handoff", "storage", "prepare"]);
export const STAGE_UNITS = Object.freeze(Object.fromEntries(BOOT_STAGES.map((stage) =>
  [stage, `photo-wall-node-${stage}.service`])));
const STOPPED = Object.freeze(new Set(["refused", "failed"]));
const OOM_PREFIX = "oom_kill:";
const MEMCG = "memcg_present";

/** The boot report of the host facts record (G12 `facts.boot`), or null when not reported. */
function bootReport(facts) {
  const boot = facts?.boot;
  return boot !== null && typeof boot === "object" ? boot : null;
}

/**
 * The base stages that stopped, in boot order, each as `{stage, record}` (`record` absent when
 * the stage wrote none). A stage stops when its record says refused or failed, or when PID1
 * lists its own unit failed while its record is `running` or absent: the process was killed
 * before its exit write (an out-of-memory victim, TimeoutStartSec's SIGTERM) or the write
 * failed (docs/node-4gb-memory-design.md §6). Both boot items read this one rule. When the
 * failed units were not read (`failed_units` null, errata E-T3-2) only the records decide: a
 * `running` record stays running, neither stopped nor cleared.
 */
function stoppedStages(boot) {
  const stages = Array.isArray(boot.stages) ? boot.stages : [];
  const units = Array.isArray(boot.failed_units) ? new Set(boot.failed_units) : null;
  return BOOT_STAGES.flatMap((name) => {
    const record = stages.find((stage) => stage?.stage === name);
    const unitFailed = units !== null && units.has(STAGE_UNITS[name])
      && (record === undefined || record.state === "running");
    return STOPPED.has(record?.state) || unitFailed ? [{ stage: name, record }] : [];
  });
}

/**
 * Boot preparation (docs/node-4gb-memory-design.md §4.3 T4, §6): the first stage in boot order that stopped,
 * because the cause precedes its effects; else the first running; else done once `prepare` is
 * done; else not started. A stop is an alarm.
 */
function readBootPreparation(boot) {
  const stages = Array.isArray(boot.stages) ? boot.stages : [];
  const ordered = BOOT_STAGES.map((name) => stages.find((stage) => stage?.stage === name))
    .filter((stage) => stage !== undefined);
  const [first] = stoppedStages(boot);
  if (first !== undefined && !STOPPED.has(first.record?.state)) {
    return { band: "alarm", text: `boot preparation failed at ${first.stage} (unit failed, no exit record)` };
  }
  if (first !== undefined) {
    const stopped = first.record;
    const at = `boot preparation ${stopped.state} at ${stopped.stage}`;
    const numbers = isNumber(stopped.required_bytes) && isNumber(stopped.room_bytes);
    if (stopped.state === "refused" && numbers) {
      const [needs, room] = shortfall(stopped.required_bytes, stopped.room_bytes);
      return { band: "alarm", text: stopped.fault === "node_memory_class"
        ? `${at}: needs ${needs} of memory, the box has ${room}`
        : `${at}: needs ${needs}, room ${room}` };
    }
    return { band: "alarm", text: typeof stopped.fault === "string" ? `${at} (${stopped.fault})` : at };
  }
  const running = ordered.find((stage) => stage.state === "running");
  if (running !== undefined) return { band: null, text: `boot preparation running: ${running.stage}` };
  const prepared = ordered.some((stage) => stage.stage === "prepare" && stage.state === "done");
  return { band: null, text: prepared ? "boot preparation done" : "boot preparation not started" };
}

/**
 * Base units: PID1's failed photo-wall units, less the unit of each stage boot preparation
 * reads as stopped (its stop is that item's incident, so one cause raises one). A stage unit
 * whose stage did not stop stays listed. Any is an alarm. Units Host Management could not read
 * (`failed_units` null) read Unknown with no band: never "no base unit failed".
 */
function readBaseUnits(boot) {
  if (!Array.isArray(boot.failed_units)) return { why: "failed units not read", band: null };
  const repeated = new Set(stoppedStages(boot).map(({ stage }) => STAGE_UNITS[stage]));
  const names = boot.failed_units.filter((name) => typeof name === "string" && !repeated.has(name));
  const more = isNumber(boot.failed_units_more) && boot.failed_units_more > 0 ? boot.failed_units_more : 0;
  if (names.length === 0 && more === 0) return { band: null, text: "no base unit failed on this boot" };
  const listed = names.length === 0 ? `${more} not named`
    : `${names.join(" · ")}${more > 0 ? ` and ${more} more` : ""}`;
  return { band: "alarm",
    text: `base ${names.length + more === 1 ? "unit" : "units"} failed on this boot: ${listed}` };
}

/** Out-of-memory kills per slice (`oom_kill:<slice>`), most first; any kill is a notice. */
function readOutOfMemory(rows) {
  const kills = rows.map((row) => [row.name.slice(OOM_PREFIX.length), row.value])
    .filter(([, value]) => value > 0)
    .sort(([a, x], [b, y]) => (y - x) || (a < b ? -1 : a > b ? 1 : 0));
  return kills.length === 0 ? { band: null, text: "No out-of-memory kills on this boot" }
    : { band: "notice", text: `Out-of-memory kills on this boot: ${kills.map(([slice, value]) =>
      `${slice} ${value}`).join(" · ")}` };
}

/**
 * Memory limits: the kernel's memory controller (`memcg_present`). Without it no slice's
 * MemoryMax= is enforced; the base still mounts its store (report-only, errata E-FX2-1), so
 * the absence is a notice (a warning, never an alarm or an incident).
 */
function readMemoryLimits([row]) {
  return row.value >= 1 ? { band: null, text: "memory controller on: memory limits enforced" }
    : { band: "notice", text: "memory controller absent: memory limits not enforced" };
}

/** Whether a metric name belongs to a family key: exact, or `<prefix><suffix>` for a prefix. */
const inFamily = (name, family) => (family.endsWith(":")
  ? name.startsWith(family) && name.length > family.length : name === family);

/**
 * The cataloged host items. A metric item reads the metric families its `families` name (an
 * exact name, or a prefix ending in ":" that covers every `<prefix><suffix>` row): its label,
 * group, the unit Central's thresholds must name for a band to apply, its symbol and band
 * words (an item with no `bands`, like CPU, is never banded), and `format(value)`. The
 * Throttling item reads every name in its `flags`, each banded by its own served threshold,
 * and words them with `describe(rows)`. An item with `judge` bands itself: from the metric
 * rows of its families (`judge(rows)`), or, with `boot: true` and no families, from the
 * host facts record's boot report (`judge(boot)`), carrying that record's receipt.
 *
 * `families` is the item-to-family map: with NOT_SHOWN it covers every family of
 * contracts/node_observation.py METRIC_FAMILIES (tests/test_console_host_health.py).
 */
export const HOST_CATALOG = Object.freeze({
  soc_temperature: Object.freeze({
    label: "Temperature", group: "Thermal", unit: "celsius", symbol: "°C", families: ["soc_temperature"],
    bands: Object.freeze({ notice: "warm", alarm: "hot" }),
    format: (value) => `${value} °C`,
  }),
  throttling: Object.freeze({
    label: "Throttling", group: "Power and throttling", unit: "boolean", flags: THROTTLE_FLAGS,
    families: Object.keys(THROTTLE_FLAGS),
    describe: (rows) => {
      const set = (when) => rows.filter((row) => row.value >= 1 && THROTTLE_FLAGS[row.name].when === when)
        .map((row) => THROTTLE_FLAGS[row.name].word);
      const now = set("now");
      if (now.length > 0) return now.join(" · ");
      const occurred = set("occurred");
      return occurred.length === 0 ? "None now"
        : `None now · ${occurred.join(", ")} occurred recently (the firmware's sticky ` +
          `${occurred.length === 1 ? "flag" : "flags"})`;
    },
  }),
  cpu_busy: Object.freeze({
    label: "CPU", group: "Compute", unit: "percent", families: ["cpu_busy"], format: (value) => `${value} % busy`,
  }),
  runtime_available: Object.freeze({
    label: "Storage", group: "Storage", unit: "bytes", families: ["runtime_available"],
    format: (value) => `${gigabytes(value)} GB free in /run`,
  }),
  out_of_memory: Object.freeze({
    label: "Out of memory", group: "Storage", families: [OOM_PREFIX], judge: readOutOfMemory,
  }),
  memory_limits: Object.freeze({
    label: "Memory limits", group: "Storage", families: [MEMCG], judge: readMemoryLimits,
  }),
  link_speed: Object.freeze({
    label: "Link speed", group: "Network", unit: "megabits_per_second", families: ["link_speed"],
    format: (value) => `${value} Mb/s`,
  }),
  boot_preparation: Object.freeze({
    label: "Boot preparation", group: "Software", families: [], boot: true, judge: readBootPreparation,
  }),
  base_units: Object.freeze({
    label: "Base units", group: "Software", families: [], boot: true, judge: readBaseUnits,
  }),
});

/**
 * The metric families HostCore posts that no console item shows (contracts/node_observation.py
 * METRIC_FAMILIES): they reach Central and read raw on the Pi page's Health "Every reported
 * metric" and in G12. `metrics_dropped` is appended by `valid_metrics` alone.
 */
export const NOT_SHOWN = Object.freeze([
  "uptime", "load_1m", "memory_total", "memory_available", "cma_total", "cma_free",
  "memory_peak:", "metrics_dropped",
]);


const RANK = Object.freeze({ ok: 0, unknown: 1, notice: 2, alarm: 3 });
// Why a box has no row (§62): absent from a read, or no read at all because it failed.
const NOT_READ = "not read";
const READ_FAILED = "the fleet host read failed";
const RECEIPT = "host";

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);
/** "Throttled now · Under-voltage now" -> "throttled now · under-voltage now". */
const lowerFirst = (text) => text.split(" · ").map((word) => word.charAt(0).toLowerCase() + word.slice(1))
  .join(" · ");

/** A Host Management receipt as a `reported` (latest) fact: the one source of every age. */
function receipt(receivedAt, readAt) {
  return fact({ kind: "reported", source: HOST, receipt: "latest", receivedAt, readAt,
    field: "host.received_at" });
}

function item(name, fields) {
  const entry = name === RECEIPT ? { group: HOST, label: HOST } : HOST_CATALOG[name];
  return Object.freeze({ name, group: entry.group, label: entry.label, band: null, ...fields });
}

/** Every item of a state in which nothing is known: the receipt and each metric, one why. */
function allUnknown(state, why) {
  const unknown = fact({ kind: "unknown", why });
  const items = [RECEIPT, ...Object.keys(HOST_CATALOG)].map((name) =>
    item(name, { fact: unknown, band: "unknown" }));
  return Object.freeze({ state, items, worst: { fact: unknown, severity: "unknown", item: items[0] },
    severity: "unknown" });
}

/**
 * The metric rows one catalog item reads from a sample, or why it cannot: each cataloged name
 * must appear exactly once with a number ("two values reported" wins over "not reported").
 */
function readRows(name, host) {
  const entry = HOST_CATALOG[name];
  if (entry.judge !== undefined) {
    // Every row of its families (an exact name, or each `<prefix><suffix>`), each name once,
    // at least one.
    const rows = (host.metrics ?? []).filter((metric) => typeof metric?.name === "string"
      && entry.families.some((family) => inFamily(metric.name, family)) && isNumber(metric.value));
    if (new Set(rows.map((metric) => metric.name)).size !== rows.length) return { why: "two values reported" };
    if (rows.length === 0) return { why: "not reported" };
    return { rows, ...entry.judge(rows) };
  }
  const found = entry.families.map((metricName) =>
    (host.metrics ?? []).filter((metric) => metric?.name === metricName));
  if (found.some((rows) => rows.length > 1)) return { why: "two values reported" };
  if (found.some((rows) => rows.length === 0 || !isNumber(rows[0].value))) return { why: "not reported" };
  const rows = found.map(([metric]) => metric);
  return { rows, text: entry.flags ? entry.describe(rows) : entry.format(rows[0].value) };
}

/**
 * One item's reading from a box's current boot, with the receipt it carries: a metric item's
 * from the host line's metrics (`latest`), a boot item's from the host line's facts
 * (`first`, its record's receipt, renewed by any changed value). An older node that sends no
 * boot report reads "not reported", which raises no tier while reporting (§62 Tier).
 */
function readItem(name, host, facts) {
  const entry = HOST_CATALOG[name];
  if (entry.boot === true) {
    const boot = bootReport(facts);
    if (boot === null) return { why: "not reported" };
    return { ...entry.judge(boot), receipt: { receipt: "first", receivedAt: facts.first_received_at,
      field: "facts.first_received_at" } };
  }
  return { ...readRows(name, host), receipt: { receipt: "latest", receivedAt: host.received_at,
    field: "host.received_at" } };
}

/** Central's served threshold for one metric row, when it names the catalog's unit. */
function limitFor(metric, unit, thresholds) {
  if (metric.unit !== unit) return undefined;
  return (thresholds?.metrics ?? []).find((candidate) => candidate?.name === metric.name
    && candidate?.unit === unit);
}

/** One metric while reporting: its value, banded by Central's threshold when one applies. */
function reportedMetric(name, host, facts, readAt, thresholds) {
  const entry = HOST_CATALOG[name];
  const read = readItem(name, host, facts);
  if (read.why !== undefined) {
    // A judge may word its own Unknown with no band (`band: null`); otherwise Unknown is banded.
    return item(name, { fact: fact({ kind: "unknown", why: read.why }),
      band: read.band === null ? null : "unknown" });
  }
  const reported = (band) => item(name, { band, fact: fact({ kind: "reported", source: HOST,
    value: read.text, readAt, ...read.receipt }) });
  // A self-judging item's band is its own (a stopped boot stage, a failed unit, a kill): no Central
  // threshold is read for it.
  if (entry.judge !== undefined) return reported(read.band);
  if (entry.flags) {
    // Each flag is banded by its own served threshold; the item takes the worst.
    const limits = read.rows.map((metric) => [metric, limitFor(metric, entry.unit, thresholds)]);
    for (const band of ["alarm", "notice"]) {
      if (limits.some(([metric, limit]) => isNumber(limit?.[`${band}_at`]) && metric.value >= limit[`${band}_at`])) {
        return item(name, { band, words: lowerFirst(read.text), fact: fact({ kind: "derived", value: read.text,
          basis: "the firmware flag is set, Central's threshold" }) });
      }
    }
    return reported(limits.some(([, limit]) => limit !== undefined) ? "ok" : null);
  }
  if (entry.bands === undefined) return reported(null);
  const [metric] = read.rows;
  const limit = limitFor(metric, entry.unit, thresholds);
  for (const band of ["alarm", "notice"]) {
    const at = limit?.[`${band}_at`];
    if (isNumber(at) && metric.value >= at) {
      return item(name, { band, fact: fact({ kind: "derived", value: `${read.text} · ${entry.bands[band]}`,
        basis: `at or above ${at} ${entry.symbol}, Central's threshold` }) });
    }
  }
  return reported(limit === undefined ? null : "ok");
}

/** One metric as it was at the last report, unbanded (silent). */
function lastReportedMetric(name, host, facts, readAt) {
  const read = readItem(name, host, facts);
  if (read.why !== undefined) return item(name, { fact: fact({ kind: "unknown", why: read.why }) });
  return item(name, { fact: fact({ kind: "reported", source: HOST, value: `${read.text} at last report`,
    readAt, ...read.receipt }) });
}

/** Whether Central's hub, reachable, does not hold the box's leaf (`bus_link`). */
const offTheHub = (link) => link?.hub === "reachable" && link.linked === false;

function judged(state, items, fallback) {
  const ranked = items.filter((entry) => entry.band !== null && entry.band !== "ok"
    && (state !== "reporting" || entry.band !== "unknown"));
  const top = ranked.reduce((best, entry) => (best === null || RANK[entry.band] > RANK[best.band]
    ? entry : best), null);
  const severity = fallback ?? (top === null ? "ok" : top.band);
  return Object.freeze({ state, items: Object.freeze(items), severity,
    worst: top === null ? null : { fact: top.fact, severity: top.band, item: top } });
}

/**
 * Classify one box's fleet host row.
 *
 * @param {object|null} row `hostRow(read, deviceId)`
 * @param {object|null} read the served G12 document (`read_at`, `thresholds`)
 * @returns {HostHealth}
 */
export function classifyHost(row, read) {
  return classify(row, read, NOT_READ);
}

function classify(row, read, absent) {
  if (row == null) return allUnknown("not_read", absent);
  const readAt = read?.read_at ?? null;
  const thresholds = read?.thresholds ?? null;
  const limit = isNumber(thresholds?.host_silent_after_seconds) ? thresholds.host_silent_after_seconds : null;
  const host = row.host ?? null;
  const facts = row.facts ?? null;
  if (host === null) return allUnknown("never", `no ${HOST} report on its line`);
  const newest = receipt(host.received_at, readAt);
  const metrics = Object.keys(HOST_CATALOG);
  if (limit !== null && offTheHub(row.bus_link) && newest.age !== null && newest.age > limit) {
    const silence = fact({ kind: "derived", value: `${HOST} silent · last reported ${formatAge(newest.age)} ago`,
      basis: `off Central's hub, no report for over ${limit} s, Central's limit` });
    return judged("silent", [item(RECEIPT, { fact: silence, band: "alarm",
      brief: `${HOST} silent ${formatAge(newest.age)}` }),
      ...metrics.map((name) => lastReportedMetric(name, host, facts, readAt))], "alarm");
  }
  return judged("reporting", [item(RECEIPT, { fact: newest }),
    ...metrics.map((name) => reportedMetric(name, host, facts, readAt, thresholds))]);
}

/**
 * One box judged from the shell's fleet host read (§62), the one way a page reads a box from
 * `FleetHosts`, so the "Read failed" wording cannot drift between pages: a failed read with no earlier
 * result words every item "Unknown: the fleet host read failed"; a read that does not list the box,
 * "Unknown: not read". A failed read with an earlier result judges those last good values (the page
 * names the failure beside them).
 *
 * @param {import("./fleetHosts.js").FleetHostsRead} hosts
 * @param {string} deviceId
 * @returns {{row: object|null, health: HostHealth}}
 */
export function judgeHost(hosts, deviceId) {
  const row = hostRow(hosts.read, deviceId);
  return Object.freeze({ row,
    health: classify(row, hosts.read, hosts.read == null && hosts.failed ? READ_FAILED : NOT_READ) });
}

/** "Frame lobby-left", "Frames a, b". */
function framesWord(frames) {
  return `${frames.length === 1 ? "Frame" : "Frames"} ${frames.join(", ")}`;
}

/**
 * One judged item in words, without its basis: an incident's text after the dash, and the
 * Status chip's text when `brief` (§62). An unknown fact keeps its "Unknown: " prefix.
 *
 * @param {HostItem} entry
 * @param {{brief?: boolean}} [options]
 * @returns {string}
 */
export function hostWords(entry, { brief = false } = {}) {
  if (brief && entry.brief !== undefined) return entry.brief;
  if (entry.words !== undefined) return entry.words;
  return entry.fact.kind === "unknown" ? factText(entry.fact) : entry.fact.value;
}

/**
 * The incidents of one box's classification (§62): exactly the classifier's alarm items, so
 * Home and the chip cannot disagree. Silent and Refused carry one
 * alarm item (the receipt), because the classifier bands nothing else outside `reporting`; a
 * Reporting row's alarms are its threshold items (a now flag, the temperature alarm, App
 * Manager's storage refusal) and its boot items (a stopped boot stage, a failed base unit).
 * Never reported is the one Unknown incident.
 */
function incidentItems(health) {
  if (health.state === "never") return [health.items[0]];
  return health.items.filter((entry) => entry.band === "alarm");
}

/**
 * The host incidents Home lists (§62): Bound Players only (an Unbound Player raises
 * none), from a read that did not fail. Each names the Player and its Frames: "pi-07 (Frame
 * lobby-left) — throttled now".
 *
 * @param {object|null} snapshot
 * @param {object|null} read the served G12 document; null when not read or the read failed
 * @param {{devices?: Map<string, object>}|null} [bootFacts] for the Players' names
 * @returns {HostIncident[]}
 */
export function hostIncidents(snapshot, read, bootFacts = null) {
  if (read == null) return [];
  const incidents = [];
  for (const row of playersByDevice(snapshot, bootFacts)) {
    if (row.standing !== "bound" || row.frames.length === 0) continue;
    const health = classifyHost(hostRow(read, row.deviceId), read);
    const frames = [...new Set(row.frames.map((entry) => entry.frameId))];
    for (const entry of incidentItems(health)) {
      incidents.push(Object.freeze({
        key: `player:${row.deviceId}:${entry.name}`, deviceId: row.deviceId, name: row.name, frames,
        hardwareHref: formatRoute({ section: "hardware", id: row.deviceId }),
        severity: entry.band === "alarm" ? "alarm" : "unknown",
        // What Home words for itself (domain/home-reports.ts): the box's state, and the judged
        // item in its own words, which only a reporting box's are plain enough to show.
        state: health.state, words: hostWords(entry),
        text: `${row.name} (${framesWord(frames)}) — ${hostWords(entry)}`,
      }));
    }
  }
  return incidents;
}

/**
 * The Frame page Overview's host chip (§62): the box's worst item ("pi-07 · throttled now", "pi-07 ·
 * Host Management silent 3 min"), else its receipt ("pi-07 · Host Management last reported 3 s
 * ago").
 *
 * @param {string} name the Player's name
 * @param {HostHealth} health `classifyHost(row, read)`
 * @returns {{text: string, severity: HostSeverity}}
 */
export function hostChip(name, health) {
  const words = health.worst === null ? factText(health.items[0].fact)
    : hostWords(health.worst.item, { brief: true });
  return Object.freeze({ text: `${name} · ${words}`, severity: health.severity });
}

// The values a Node's page lists under its Node section's Details, in order.
const READINGS = Object.freeze(["soc_temperature", "cpu_busy", "runtime_available"]);
const text = (value) => typeof value === "string" && value !== "";

/**
 * A Node's readings as it last stated them, unjudged: no band, no threshold, no verdict (how the Node
 * is, it says itself). Each record's values carry the one time Central recorded it.
 *
 * @param {object|null} row `hostRow(read, deviceId)`
 * @returns {{statedAt: number|null, values: Array<{label: string, text: string}>, every: string[]}}
 *   `every`: each metric the newest sample carries, known or not, as "name: value unit"
 */
export function readings(row) {
  const host = row?.host ?? null;
  const facts = row?.facts ?? null;
  const metric = (name) => {
    const read = host === null ? null : readRows(name, host);
    return read?.text === undefined ? [] : [{ label: HOST_CATALOG[name].label, text: read.text }];
  };
  const named = (label, value) => (text(value) ? [{ label, text: value }] : []);
  return {
    statedAt: host?.received_at ?? null,
    values: [...READINGS.flatMap(metric), ...named("Network address", facts?.address),
      ...named("Network", [facts?.interface, facts?.link_state].filter(text).join(" ")), ...metric("link_speed"),
      ...named("Kernel", facts?.kernel_release), ...named("Base system", facts?.base_tag),
      ...(facts?.reset_cause === "watchdog" ? [{ label: "Last start", text: "after a hardware watchdog reset" }] : [])],
    every: (host?.metrics ?? []).map((stated) => `${words(stated?.name)}: ${stated?.value} ${stated?.unit}`),
  };
}
