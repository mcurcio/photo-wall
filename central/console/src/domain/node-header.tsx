import type * as React from "react";

import { EntityHeader } from "../patterns/entity-header";
import { Note } from "../patterns/fact-row";
import { formatRoute } from "../routes.js";

export interface NodeHeaderProps {
  /** "Hall Node" */
  name: string;
  headingRef?: React.Ref<HTMLHeadingElement>;
  /** "Retired 3 d ago"; null for a Node in use. */
  retired?: string | null;
  /** Naming it (domain/node-name.tsx). */
  actions?: React.ReactNode;
  /** One line under the name: while Central does not answer, since when. */
  children?: React.ReactNode;
}

/** A Node's page's header: its name as the page's `h1` and the way back. How the Node is, what it feeds
 * and what can be asked of it stand with the layer each belongs to (design language T3). */
export function NodeHeader({ name, headingRef, retired = null, actions, children }: NodeHeaderProps) {
  return (
    <EntityHeader title={name} level={1} headingRef={headingRef} actions={actions}
      back={{ text: "All hardware", href: formatRoute({ section: "hardware" }) }}>
      {retired !== null && <Note>{retired}</Note>}
      {children}
    </EntityHeader>
  );
}
