import type * as React from "react";

export interface ChoiceGroupProps {
  /** The group's element id: a form's problem list focuses its first control. */
  id: string;
  label: string;
  /** What is wrong with the choice, under the group. */
  reason?: string | null;
  /** Said in place of the choices when there is nothing to choose. */
  empty?: string | null;
  children: React.ReactNode;
}

/** ChoiceGroup: a fieldset of choices that carry their own look (cards), with its label and its problem. */
export function ChoiceGroup({ id, label, reason = null, empty = null, children }: ChoiceGroupProps) {
  const reasonId = `${id}-reason`;
  return (
    <fieldset id={id} aria-describedby={reason === null ? undefined : reasonId} aria-invalid={reason === null ? undefined : true}
      className="m-0 flex min-w-0 flex-col gap-2 border-0 p-0">
      <legend className="mb-2 p-0 text-sm font-medium text-label">{label}</legend>
      {empty !== null ? <p className="m-0 text-sm text-muted">{empty}</p> : children}
      {reason === null ? null : <p id={reasonId} className="m-0 text-sm font-medium text-alarm">{reason}</p>}
    </fieldset>
  );
}
