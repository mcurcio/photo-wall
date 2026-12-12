import type { CentralJobView, CentralLayerView } from "../generated/contract";
import { FactRow } from "../patterns/fact-row";
import { LayerStatus, Say } from "../patterns/layer-status";
import { instantWords } from "../timeWords.js";
import { Button } from "../ui/button";
import type { CentralHealth } from "./central-words";
import { centralSays, centralUnanswered, JOB_WORDS, planningIssueWords } from "./central-words";

export interface CentralLayerProps {
  /** What Central states of itself; null: its read did not answer. */
  central: CentralLayerView | null;
  /** The /healthz poll: what is known while Central cannot state itself. */
  health: CentralHealth;
  now: number | null;
  loading?: boolean;
  /** Read again now; offered only when Central did not answer (a database that is away, or its regular
   * work that stopped, is put right where Central runs). */
  onRetry?: () => void;
}

const JOB_STATES: Record<CentralJobView["state"], string> = {
  ok: "ran through", failing: "keeps failing", skipped: "not run: the job before it failed",
};

/** Central's own section on Hardware, above the Nodes: while it is at fault every Node may read Can't
 * tell, and this is why. */
export function CentralLayer({ central, health, now, loading = false, onRetry }: CentralLayerProps) {
  const jobs = central?.jobs ?? [];
  // What Central could not work out of itself, each with its reason (the fault names only the first Scene).
  const issues = (central?.faults ?? []).flatMap((fault) => fault.issues ?? []).map(planningIssueWords);
  const said = centralSays(central, health);
  return (
    <LayerStatus title="Central" loading={loading} chips={said.chips} receipt={said.receipt} says={said.says}
      action={onRetry !== undefined && centralUnanswered(central, health) ? <Button onClick={onRetry}>Try again</Button> : undefined}
      details={jobs.length === 0 && issues.length === 0 ? undefined : (
        <>
          {[...new Map(issues.map((say) => [`${say.text}${say.links?.[0]?.href ?? ""}`, say])).entries()].map(([key, say]) => (
            <Say key={key} say={say} />))}
          {jobs.map((job) => <JobRow key={job.name} job={job} now={now} />)}
        </>
      )} />
  );
}

function JobRow({ job, now }: { job: CentralJobView; now: number | null }) {
  const at = (when: number | null) => (when === null ? null : instantWords(when, now));
  const since = job.state === "ok" || job.since === null ? "" : ` since ${at(job.since)}`;
  return (
    <FactRow label={JOB_WORDS[job.name]} tone="reported">
      {[`${JOB_STATES[job.state]}${since}`, job.last_success === null ? "not run through yet" : `last ran through ${at(job.last_success)}`,
        job.state === "ok" ? null : job.reason].filter((part) => part !== null).join(" · ")}
    </FactRow>
  );
}
