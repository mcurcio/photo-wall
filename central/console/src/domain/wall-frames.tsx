import { StatusRows } from "../patterns/status-rows";
import { formatRoute } from "../routes.js";
import type { Severity } from "../design/tokens";
import { Link } from "../ui/link";
import { frameLabel, frameOverview } from "./fed-frame";
import { frameChip, frameStatusIn } from "./frame-status";

/** One step left to do on a Frame (unfinished.js `wallUnfinished`). */
export interface UnfinishedStep { frameId: string; step: "place" | "bind" | "display" | "calibrate"; route: object }

// Each step's wording and the name of the mode or Frame page tab that does it (console DDD §62).
const STEPS = {
  place: { text: "Not on the plan", link: "Edit layout" },
  bind: { text: "Needs a Node", link: "Hardware" },
  display: { text: "Display changed", link: "Hardware" },
  calibrate: { text: "Needs calibration", link: "Position" },
} as const;

/**
 * The Wall's To finish list (console DDD §61, G1-G2): one row for each step left, in Frame order: the Frame
 * by name, what is left, and one link to where it is done. No write, and nothing when nothing is left.
 */
export function ToFinish({ snapshot, steps }: { snapshot: object | null; steps: readonly UnfinishedStep[] }) {
  return (
    <StatusRows title="To finish" rows={steps.map(({ frameId, step, route }) => {
      const name = frameLabel(snapshot, frameId);
      return {
        id: `${frameId}:${step}`, name, href: frameOverview(frameId),
        chip: { severity: "todo" as const, label: STEPS[step].text },
        way: (
          <Link href={formatRoute(route as never)} alone onward label={`${STEPS[step].link}: ${name}`}>
            {STEPS[step].link}
          </Link>
        ),
      };
    })} />
  );
}

/**
 * One wall's Frames as a list: what a phone shows in place of the plan, whose tiles are too small there to
 * read or press. Each Frame by name with how it is; its name opens its page.
 */
export function WallFrames({ snapshot, surfaceId }: { snapshot: object | null; surfaceId: string | null }) {
  const frames = (snapshot as { inventory?: { frames?: { id: string; surface_id: string }[] } } | null)?.inventory?.frames ?? [];
  return (
    <StatusRows title="Frames" rows={frames.filter((frame) => frame.surface_id === surfaceId).map((frame) => {
      const chip = frameChip(frameStatusIn(snapshot, frame.id)) as { severity: Severity; label: string };
      return { id: frame.id, name: frameLabel(snapshot, frame.id), href: frameOverview(frame.id), chip, way: null };
    }).sort((a, z) => a.name.localeCompare(z.name))} />
  );
}
