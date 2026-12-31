import type * as React from "react";

import type { Severity } from "../design/tokens";
import { Link } from "../ui/link";
import { StatusChip } from "../ui/status-chip";

/** What every row of things names first: the thing, where its name leads, and its state. */
export interface RowHeadProps {
  name: string;
  /** The name's link. */
  href: string;
  chip: { severity: Severity; label: string };
}

/** RowHead: the start of a row in StatusRows and QuestionRows, so a thing reads the same in both. */
export function RowHead({ name, href, chip }: RowHeadProps): React.JSX.Element {
  return (
    <>
      <span className="min-w-0 text-base font-medium wrap-anywhere">
        <Link href={href} alone>{name}</Link>
      </span>
      <StatusChip severity={chip.severity}>{chip.label}</StatusChip>
    </>
  );
}
