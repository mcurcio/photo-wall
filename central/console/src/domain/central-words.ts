/**
 * Central's own state in words (decision 0038, step 6), for its section on Hardware and the top bar's
 * pill: what Central states of itself (central/fleet/central_layer.py, on the fleet host read), each
 * code an exhaustive `Record` over the generated contract. What it cannot state is said from what is
 * missing: its database gone, its regular work stopped (both from /healthz, which answers then), or no
 * answer at all. Pure.
 */
import type { Severity } from "../design/tokens";
import { CONSTANTS } from "../generated/contract.ts";
import type { CentralFaultCode, CentralFaultView, CentralLayerView, JobName } from "../generated/contract.ts";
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
  measurement: "Measuring photos",
  "node-retention": "Clearing old records",
  "operator-session-retention": "Clearing old records",
};

const named = ({ frames }: CentralFaultView): LayerSay["links"] =>
  frames?.map((frame) => ({ text: frame.name, href: frameOverview(frame.id) }));

const FAULTS: Record<CentralFaultCode, { label: string; says: (fault: CentralFaultView) => LayerSay[] }> = {
  not_planning: { label: "Not planning the show", says: () => [
    { text: "Its regular work has stopped. The Nodes carry on with what they have." }, { text: "Restart Central where it runs." }] },
  job_failing: { label: "Part of its work keeps failing", says: ({ job }) => [
    { text: `${job == null ? "One of its regular jobs" : JOB_WORDS[job]} keeps failing.` }] },
  background_stopped: { label: "Can't reach any Node", says: () => [
    { text: "Central's background service has stopped." }, { text: "Start it where Central runs." }] },
  nodes_unreachable: { label: "Can't reach any Node", says: () => [
    { text: "The part of Central that talks to the Nodes is not answering. Central keeps trying." }] },
  hub_not_set_up: { label: "Not set up to reach Nodes", says: () => [{ text: "This Central has no connection to Nodes set up." }] },
  planning_left_out: { label: "Could not plan everything", says: ({ scene_id: scene }) => [
    { text: "Part of the coming hour could not be worked out.", links: scene == null ? undefined
      : [{ text: "Open the Scene", href: formatRoute({ section: "scenes", id: scene, flow: "edit", step: "photos" }), onward: true }] }] },
  no_instructions: { label: "No instructions sent", says: (fault) => [
    { text: "It has not told these Frames what to show:", links: named(fault) }] },
  behind: { label: "Behind on instructions", says: (fault) => [
    { text: `These Frames have carried on by themselves for over ${hoursWords(CONSTANTS.CONTINUATION_LIMIT_SECONDS)}:`, links: named(fault) }] },
};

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
  // Nothing it lists needs a person: it works, or is still starting.
  const lead = central.state === "at_fault" ? [] : central.state === "starting" ? STARTING.chips : [WORKING];
  return { chips: [...lead, ...chips.values()], says: faults.flatMap((fault) => FAULTS[fault.code].says(fault)) };
}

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
  return chips[0] === CANT_TELL_CHIP ? CANT_TELL_CHIP : WORKING;
}
