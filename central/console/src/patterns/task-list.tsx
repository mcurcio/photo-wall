import type { Severity } from "../design/tokens";
import { SeverityMark } from "../ui/severity";

export interface Task {
  id: string;
  name: string;
  /** Its state in words ("2 of 6 matched"). */
  state: string;
  /** `ok` done, `todo` not yet, `unknown` a guess that needs nothing now, `notice` it stopped. None: it
   * has no state (something to do any time). */
  severity: Severity | null;
  /** It can't be done now; `state` says when. */
  disabled?: boolean;
}

export interface TaskListProps {
  label: string;
  tasks: readonly Task[];
  disabled?: boolean;
  onOpen: (id: string) => void;
}

/**
 * TaskList (GOV.UK's task list): the parts of a job, each with its state read from what was done, so it
 * can't go stale; press one to do it, in any order, again if you like. On a phone the state stands
 * under the name. It has no Finish: the caller
 * offers the next one.
 */
export function TaskList({ label, tasks, disabled = false, onOpen }: TaskListProps) {
  return (
    <ul aria-label={label} className="m-0 flex list-none flex-col p-0">
      {tasks.map((task) => (
        <li key={task.id} className="border-t border-line first:border-t-0">
          <button type="button" disabled={disabled || task.disabled} onClick={() => onOpen(task.id)}
            className={"flex min-h-11 w-full min-w-0 cursor-pointer items-center justify-between gap-x-4 gap-y-0.5 border-0 bg-transparent px-0 py-2 text-left "
              + "font-sans text-sm text-text max-md:flex-col max-md:items-start hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus "
              + "disabled:cursor-not-allowed disabled:opacity-60"}>
            <span className="min-w-0 font-medium wrap-anywhere">{task.name}</span>
            <span className="flex min-w-0 items-baseline gap-1.5 text-right text-muted max-md:text-left">
              {task.severity !== null && <SeverityMark severity={task.severity} />}
              <span className="wrap-anywhere">{task.state}</span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
