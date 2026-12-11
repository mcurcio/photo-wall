import * as React from "react";

import type { Severity } from "../design/tokens";
import { Disclosure } from "../ui/disclosure";
import { Link } from "../ui/link";
import { Section } from "../ui/section";
import { Skeleton } from "../ui/skeleton";
import { StatusChip } from "../ui/status-chip";

export interface LayerChip {
  severity: Severity;
  label: string;
}

/** One sentence, and where it leads. */
export interface LayerSay {
  text: string;
  /** Each to a page: `onward` draws the trailing "›"; a name in the sentence has none. */
  links?: readonly { text: string; href: string; onward?: boolean }[];
}

export interface LayerStatusProps {
  /** "Player", "HDMI 1", "Display" */
  title: string;
  /** The thing itself: "MNN". */
  name?: string;
  /** Its state, and each thing wrong with it. */
  chips: readonly LayerChip[];
  /** Beside the chips: "Stated 21:04", "last heard 21:04", "when last asked, 07:00". */
  receipt?: string;
  /** Why, and what to do about it. */
  says?: readonly LayerSay[];
  /** The layer's one button. */
  action?: React.ReactNode;
  details?: React.ReactNode;
  /** Its facts, a request in progress, a LayerStatus inside it. */
  children?: React.ReactNode;
  /** Not read yet: the heading over a skeleton. */
  loading?: boolean;
}

const Inside = React.createContext(false);

/**
 * LayerStatus (design language §4): one part that states itself: what it is, its state in chips,
 * since when, why, the one thing to do about it, and its evidence under Details. Drawn the same for
 * every part, and inside another as a named group behind a rule. It judges nothing and knows no
 * word: what it draws was stated by the part and worded in src/domain.
 */
export function LayerStatus({
  title, name, chips, receipt, says = [], action, details, children, loading = false,
}: LayerStatusProps) {
  const frame = React.useContext(Inside) ? "nested" : "plain";
  if (loading) {
    return (
      <Section title={title} frame={frame}>
        <div aria-busy="true" className="flex flex-col gap-2"><Skeleton shape="line" /></div>
      </Section>
    );
  }
  return (
    <Section title={title} frame={frame} beside={
      <>
        {name !== undefined && <span className="text-base font-medium wrap-anywhere text-text">{name}</span>}
        {chips.map((chip) => <StatusChip key={chip.label} severity={chip.severity}>{chip.label}</StatusChip>)}
        {receipt !== undefined && <span className="text-sm text-muted">{receipt}</span>}
      </>
    }>
      <Inside.Provider value={true}>
        <div className="flex min-w-0 flex-col gap-2 text-sm text-text">
          {says.map((say) => <Say key={say.text} say={say} />)}
          {children}
          {action !== undefined && action !== null && action !== false && (
            <div className="flex flex-wrap gap-3 max-md:flex-col">{action}</div>
          )}
          {details !== undefined && <Disclosure summary="Details">{details}</Disclosure>}
        </div>
      </Inside.Provider>
    </Section>
  );
}

function Say({ say: { text, links = [] } }: { say: LayerSay }) {
  return (
    <p className="m-0 min-w-0 wrap-anywhere">
      {text}
      {links.map((link, index) => (
        <React.Fragment key={link.href}>
          {index === 0 ? " " : ", "}
          <Link href={link.href} onward={link.onward}>{link.text}</Link>
        </React.Fragment>
      ))}
    </p>
  );
}
