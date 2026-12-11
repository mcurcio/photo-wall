import type * as React from "react";

import type { CausePlace } from "../generated/contract";
import { Note } from "../patterns/fact-row";
import { formatRoute } from "../routes.js";
import { Link } from "../ui/link";
import { SrOnly } from "../ui/sr-only";

export const FIND_THE_CAUSE = "Find the cause";
export const CAUSE_NOT_KNOWN = "cause not known";

/** The one place a target Central serves (`CausePlace`) becomes an address: where that layer says its
 * cause and what to do about it. */
export function causeHref(at: CausePlace): string {
  switch (at.kind) {
    case "node": return formatRoute({ section: "hardware", id: at.device_id, part: at.part });
    case "central": return formatRoute({ section: "hardware" });
    case "scene": return formatRoute({ section: "scenes", id: at.scene_id, flow: "edit", step: "photos" });
    case "library": return formatRoute({ section: "photo-library" });
    case "lights": return formatRoute({ section: "lights" });
  }
}

/** The same page named in words, where a card says where it leads. */
export const CAUSE_PAGE_WORDS: Record<CausePlace["kind"], string> = {
  node: "See the Node",
  central: "See Central",
  scene: "Open the Scene's photos",
  library: "Open Settings › Photo library",
  lights: "Open House › Lights",
};

export interface FindTheCauseProps {
  /** Where Central says the cause is stated; null: nobody knows it. */
  at: CausePlace | null;
  /** The Frame's name: several of these stand on one page. */
  name: string;
}

/** Find the cause (glossary): the link from a Frame to the layer that says what is wrong, or, when no layer
 * does, plain words in its place. */
export function FindTheCause({ at, name }: FindTheCauseProps): React.JSX.Element {
  const about = <SrOnly>{`: ${name}`}</SrOnly>;
  return at === null ? <Note>{CAUSE_NOT_KNOWN}{about}</Note>
    : <Link href={causeHref(at)} onward alone>{FIND_THE_CAUSE}{about}</Link>;
}
