import type { NodeRebootView } from "../generated/contract";
import { ProblemCard, type ProblemAction } from "../patterns/problem-card";
import { REBOOT_FAILED, rebootFailure, rebootLate } from "./reboot";

/**
 * What came of a reboot that failed or is late, drawn the same whoever asked it (this page, Home, another
 * person or an Install) and in place of its steps' own line (`StepProgress` `told`), so the reason is
 * said once. The words are domain/reboot.ts's.
 */
export function RebootProblem({ reboot, subject, untold = false, action }: {
  reboot: NodeRebootView;
  /** "Node 3f2a9c"; absent: the section it stands in names it. */
  subject?: string;
  untold?: boolean;
  action?: ProblemAction;
}) {
  if (reboot.failure === null) {
    const late = rebootLate(untold);
    return (
      <ProblemCard scope="action" variant="inline" subject={subject} live
        verdict={{ severity: late.severity, label: late.label, receipt: null }} what={late.why} doing={late.doing} action={action} />
    );
  }
  return (
    <ProblemCard scope="action" variant="inline" subject={subject} live
      verdict={{ severity: "alarm", label: REBOOT_FAILED[reboot.failure], receipt: null }}
      what={`${rebootFailure(reboot)}.`} doing="Photo Wall does not try again by itself." action={action} />
  );
}
