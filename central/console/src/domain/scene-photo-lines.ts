/**
 * What the last planning pass could not do with one Scene, Frame by Frame (decision 0038, N3): Central keeps
 * it (central/planning_outcome.py) and the Scene's Photos step says it above the Sources, where it is changed
 * (and the notice of a Scene that can't be edited here, so Find the cause never ends where no cause is said).
 * A Source's own trouble is its card's to say. Pure.
 */
import { sourceName } from "../sourceNames.js";
import { sinceTime } from "../timeWords.js";
import { frameNames } from "./fed-frame.ts";

interface PlanningIssue {
  code: string; target?: string | null; scene_id?: string | null; source_ref?: string | null; reason?: string | null;
}
interface Read {
  readAt?: number;
  planning?: { issues?: readonly PlanningIssue[]; since?: number | null };
}

/** What a Frame was left without, after its name. */
const FRAME_LINES: Readonly<Record<string, string>> = {
  no_eligible_candidates: "no photo fits it.",
  no_photo_free: "every photo that fits is on another Frame, or is not prepared yet.",
  authored_no_eligible_alternative: "none of its chosen photos fits it.",
};
const NOT_PREPARED = "asset_preparation_failed";
/** The Photo source's own trouble: its card says it (central/planning_codes.py SOURCE_PLANNING_CODES). */
const SOURCE_CARD_SAYS: ReadonlySet<string> = new Set(["source_missing", "source_empty", "source_not_ready"]);
const REFUSED = "intent_refused";
const UNBOUND = "frame_unbound";

/** What Central could not work out of this Scene itself (central/planning_codes.py `centrals_own`): the
 * refusal's reason as the Planner words it, a Frame it names that no port feeds, else one plain line. */
function centralLine({ code, target, reason }: PlanningIssue, names: ReadonlyMap<string, string>): string {
  if (code === UNBOUND && target) {
    const id = target.replace(/^frame:/, "");
    return `${names.get(id) ?? `Frame ${id}`}: no HDMI port feeds it, so Central plans nothing for it.`;
  }
  if (code === REFUSED) return reason ? `Central could not plan it: ${reason.replace(/\.$/, "")}.` : "Central could not plan it.";
  return "Part of it could not be planned.";
}

const issuesOf = (snapshot: object | null, sceneId: string | undefined): readonly PlanningIssue[] =>
  (sceneId === undefined ? [] : ((snapshot as Read | null)?.planning?.issues ?? []).filter((issue) => issue.scene_id === sceneId));

/** One line per trouble the last planning pass had with this Scene, Frames in name order; [] when none. */
export function scenePhotoLines(snapshot: object | null, sceneId: string | undefined): readonly string[] {
  const issues = issuesOf(snapshot, sceneId);
  const names = frameNames(snapshot);
  const framed = issues.flatMap(({ code, target }) => {
    if (!Object.hasOwn(FRAME_LINES, code) || !target) return [];
    const id = target.replace(/^frame:/, "");
    return [{ name: names.get(id) ?? `Frame ${id}`, text: FRAME_LINES[code] }];
  }).sort((a, b) => a.name.localeCompare(b.name) || a.text.localeCompare(b.text));
  const unprepared = issues.filter((issue) => issue.code === NOT_PREPARED)
    .map((issue) => (issue.source_ref ? `A photo of ${sourceName(issue.source_ref)} could not be prepared.` : "A photo could not be prepared."))
    .sort();
  const central = issues.filter(({ code }) => !Object.hasOwn(FRAME_LINES, code) && code !== NOT_PREPARED && !SOURCE_CARD_SAYS.has(code))
    .map((issue) => centralLine(issue, names)).sort();
  // One trouble on two showings of the Scene is one line.
  return [...new Set([...framed.map(({ name, text }) => `${name}: ${text}`), ...unprepared, ...central])];
}

/** Whose word the lines are: Central keeps since when its passes have said the same, not when the last one ran. */
export function scenePhotoLinesFrom(snapshot: object | null): string {
  const read = snapshot as Read | null;
  const since = read?.planning?.since ?? null;
  return since === null ? "From the last planning pass." : `From the last planning pass, the same since ${sinceTime(since, read?.readAt)}.`;
}
