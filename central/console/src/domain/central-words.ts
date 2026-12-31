/**
 * Central's own state in words (decision 0038, step 6), for its section on Hardware and the top bar's
 * pill: what Central states of itself (central/fleet/central_layer.py, on the fleet host read), each
 * code an exhaustive `Record` over the generated contract. What it cannot state is said from what is
 * missing: its database gone, its regular work stopped (both from /healthz, which answers then), or no
 * answer at all. Pure.
 */
import type { Severity } from "../design/tokens";
import { CONSTANTS } from "../generated/contract.ts";
import type { CentralFaultCode, CentralFaultView, CentralLayerView, CentralPlanningCode, JobName, PlanningIssue } from "../generated/contract.ts";
import type { LayerChip, LayerSay } from "../patterns/layer-status.tsx";
import { formatRoute } from "../routes.js";
import { hoursWords } from "../timeWords.js";
import type { CentralHealth } from "../useSnapshot.js";
import { frameOverview } from "./fed-frame.ts";
import { CANT_TELL_CHIP, type LayerWords } from "./layer-words.ts";

export type { CentralHealth };

const WORKING: LayerChip = { severity: "ok", label: "Working" };
const STARTING: LayerWords = { chips: [{ severity: "notice", label: "Starting" }],
  says: [{ text: "It has just started. This takes a moment." }] };
/** Central itself did not answer: the one state a person may try again. */
const NO_ANSWER: LayerWords = { chips: [CANT_TELL_CHIP], says: [{ text: "Central did not answer." }] };
const DATABASE_AWAY: LayerWords = { chips: [{ severity: "alarm", label: "Can't reach its database" }], says: [
  { text: "Nothing can be changed or planned until it is back. The Nodes carry on with what they have." },
  { text: "Check the database where Central runs." }] };

/** Each job of Central's regular work, as what keeps failing. */
export const JOB_WORDS: Record<JobName, string> = {
  runtime: "Following the schedule",
  planning: "Planning what to show",
  settle: "Finishing what was planned",
  status: "Recording how the Frames are",
  versions: "Watching a Node on its new version",
  measurement: "Measuring photos",
  "node-retention": "Clearing old records",
  "operator-session-retention": "Clearing old records",
  "wall-action-retention": "Clearing old records",
  "problem-retention": "Clearing old records",
  "daylight-model": "Following the daylight",
};

const sceneHref = (scene: string): string => formatRoute({ section: "scenes", id: scene, flow: "edit", step: "photos" });

/** What Central could not work out of itself, one issue (central/planning_codes.py `CentralPlanningCode`,
 * closed: a code Central adds and this does not word fails the typecheck), for Details: a refused Scene
 * with the reason the Planner words, a cut plan, else its plain line. A Scene's own code never reaches
 * Central's section (central/fleet/central_layer.py), so it has the Scene's one line. */
const PLANNING_LINES: Readonly<Record<CentralPlanningCode, string>> = {
  intent_refused: "A Scene could not be planned",
  plan_shortened: "The coming hour was cut short to keep planning within its limits",
  frame_unbound: "A Scene names a Frame that no HDMI port feeds",
  lock_stale_authority: "A photo kept for a Scene that has stopped is still held",
};
const centralCode = (code: PlanningIssue["code"]): code is CentralPlanningCode => Object.hasOwn(PLANNING_LINES, code);
export function planningIssueWords({ code, scene_id: scene, reason }: PlanningIssue): LayerSay {
  const lead = centralCode(code) ? PLANNING_LINES[code] : "Part of it could not be planned";
  const why = code === "intent_refused" && reason ? `: ${reason.replace(/\.$/, "")}.` : ".";
  return { text: `${lead}${why}`, links: scene == null ? undefined : [{ text: "Open the Scene", href: sceneHref(scene), onward: true }] };
}

const named = ({ frames }: CentralFaultView): LayerSay["links"] =>
  frames?.map((frame) => ({ text: frame.name, href: frameOverview(frame.id) }));

/** The background service: the media worker's process, which also keeps the hub. */
const SERVICE_AGAIN = "If this stays, start its background service again where Central runs.";

/** Each fault: its chip, what it means, and who does something about it, Central by itself or a person. */
const FAULTS: Record<CentralFaultCode, { label: string; says: (fault: CentralFaultView) => LayerSay[] }> = {
  not_planning: { label: "Not planning the show", says: () => [
    { text: "Its regular work has stopped. The Nodes carry on with what they have." }, { text: "Restart Central where it runs." }] },
  job_failing: { label: "Part of its work keeps failing", says: ({ job }) => [
    { text: `${job == null ? "One of its regular jobs" : JOB_WORDS[job]} keeps failing.` },
    { text: "Central tries again by itself. If it goes on, restart Central where it runs; Details has the reason." }] },
  background_stopped: { label: "Can't reach any Node", says: () => [
    { text: "Central's background service has stopped." }, { text: "Start it where Central runs." }] },
  nodes_unreachable: { label: "Can't reach any Node", says: () => [
    { text: "The part of Central that talks to the Nodes is not answering. Central keeps trying." }, { text: SERVICE_AGAIN }] },
  hub_not_set_up: { label: "Not set up to reach Nodes", says: () => [
    { text: "This Central has no connection to Nodes set up." },
    { text: "Set PHOTO_WALL_HUB_URL for Central's background service, then start it again." }] },
  planning_left_out: { label: "Could not plan everything", says: ({ scene_id: scene }) => [
    { text: "Part of the coming hour could not be worked out.", links: scene == null ? undefined
      : [{ text: "Open the Scene", href: sceneHref(scene), onward: true }] },
    { text: "Details says why. Central tries again by itself at each plan; a Scene it refused stays refused until it is changed." }] },
  no_instructions: { label: "No instructions sent", says: (fault) => [
    { text: "It has not told these Frames what to show:", links: named(fault) },
    { text: `Central sends them by itself once it can. ${SERVICE_AGAIN}` }] },
  behind: { label: "Behind on instructions", says: (fault) => [
    { text: `These Frames have carried on by themselves for over ${hoursWords(CONSTANTS.CONTINUATION_LIMIT_SECONDS)}:`, links: named(fault) },
    { text: `They follow Central again by themselves once its plan reaches them. ${SERVICE_AGAIN}` }] },
};

export const FAULT_CODES = Object.keys(FAULTS) as readonly CentralFaultCode[];

/** Shown and not counted: the one fault Central gives no severity is a step of setting up. */
const severityOf = (fault: CentralFaultView): Severity => fault.severity ?? "todo";

/**
 * Central's section. `central`: what it states, or null when its read did not answer; then `health`
 * (the /healthz poll) tells a database that is away and regular work that stopped from no answer.
 */
export function centralSays(central: CentralLayerView | null, health: CentralHealth): LayerWords {
  if (central === null) return withoutItsRead(health);
  const faults = central.faults;
  if (faults.length === 0) return central.state === "starting" ? STARTING : { chips: [WORKING], says: [] };
  const chips = new Map<string, LayerChip>();
  for (const fault of faults) {
    const { label } = FAULTS[fault.code];
    const severity = severityOf(fault);
    if (chips.get(label)?.severity !== "alarm") chips.set(label, { label, severity });
  }
  // A step of setting up is no fault, and no "Working" either: only a start still going on leads it.
  const lead = central.state === "starting" ? STARTING.chips : [];
  // What to do is said once, whatever it is said of.
  const says = new Map(faults.flatMap((fault) => FAULTS[fault.code].says(fault)).map((say) => [say.text, say]));
  return { chips: [...lead, ...chips.values()], says: [...says.values()] };
}

/** Whether Central did not answer at all, rather than say through /healthz what is wrong with it. */
export const centralUnanswered = (central: CentralLayerView | null, health: CentralHealth): boolean =>
  centralSays(central, health) === NO_ANSWER;

function withoutItsRead({ status, reason }: CentralHealth): LayerWords {
  if (status !== "unavailable") return NO_ANSWER;
  if (reason === "database unavailable") return DATABASE_AWAY;
  if (reason === "scheduler starting") return STARTING;
  if (reason?.startsWith("scheduler")) {
    return { chips: [{ severity: "alarm", label: FAULTS.not_planning.label }],
      says: FAULTS.not_planning.says({ code: "not_planning", severity: "alarm" }) };
  }
  return NO_ANSWER;
}

/** What the top bar says of Central: one word of the same state, in the worst colour it has.
 * `read`: whether the host read has answered or failed yet; before it has, /healthz alone speaks. */
export function centralWord(central: CentralLayerView | null, health: CentralHealth, read: boolean): LayerChip {
  if (!read && health.status === "ok") return WORKING;
  if (!read && health.status === "degraded") return { severity: "alarm", label: "At fault" };
  const { chips } = centralSays(central, health);
  const worst = (["alarm", "notice"] as const).find((severity) => chips.some((chip) => chip.severity === severity));
  if (chips[0] === STARTING.chips[0] && worst !== "alarm") return STARTING.chips[0] as LayerChip;
  if (worst !== undefined) return { severity: worst, label: "At fault" };
  if (chips.some((chip) => chip.severity === "todo")) return { severity: "todo", label: "Not set up" };
  return chips[0] === CANT_TELL_CHIP ? CANT_TELL_CHIP : WORKING;
}
