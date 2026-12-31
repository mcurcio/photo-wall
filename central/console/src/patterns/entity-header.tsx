import type * as React from "react";

import { cn } from "../ui/cn";
import { Link } from "../ui/link";
import { HealthBadge, type Verdict } from "./health-badge";
import type { OwnerLink } from "./link-to-owner";

export interface EntityHeaderProps {
  /** The entity's name: the page's heading, focusable for a moved focus. */
  title: string;
  /** 1 when the entity's name is the page's own heading (an object page); 2 under a section's. */
  level?: 1 | 2;
  headingRef?: React.Ref<HTMLHeadingElement>;
  /** The list this page belongs to. */
  back?: { text: string; href: string };
  /** The entity's other pages (a projection elsewhere), as plain links. */
  links?: readonly Pick<OwnerLink, "text" | "href">[];
  /** The entity's one status, drawn by HealthBadge right under the title; absent: none. */
  status?: Verdict | null;
  /** Since when it has that status, already worded: "since 21:04". */
  since?: string;
  /** The one way on from that status (a link, or plain words in its place), beside it; on a phone a line of its own. */
  way?: React.ReactNode;
  /** Its two or three header actions (Buttons), laid out by the header in a row that wraps, after
   * the identity facts; never moved to a menu on a phone. */
  actions?: React.ReactNode;
  /** Its identity facts. */
  children?: React.ReactNode;
  /** A picture of the entity (what a Frame presents now): with the name, just after the title, status and identity
   * facts on a wide screen (never pushed to the far edge); on a phone beside the name while both fit, else under it. Pages never style it. */
  picture?: React.ReactNode;
}

/**
 * EntityHeader: an entity page's name, its way back, its status with since when and the one way on from it, its identity, its actions and its
 * other pages. One layout for every object page's header (design language §4).
 */
export function EntityHeader({
  title, level = 2, headingRef, back, links = [], status = null, since, way, actions, children, picture,
}: EntityHeaderProps) {
  const Heading = level === 1 ? "h1" : "h2";
  const identity = (
    <div className="min-w-0 narrow:grow narrow:basis-40">
      <Heading ref={headingRef} tabIndex={-1}
        className={cn("m-0 font-medium text-text wrap-anywhere", level === 1 ? "text-2xl" : "text-xl")}>
        {title}
      </Heading>
      {status !== null && (
        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <HealthBadge verdict={status} />
          {since !== undefined && <span className="text-muted">{since}</span>}
          {way !== undefined && <div className="narrow:basis-full">{way}</div>}
        </div>
      )}
    </div>
  );
  return (
    <header className="min-w-0">
      {back && (
        <p className="m-0 mb-1 text-sm">
          <Link href={back.href}>{back.text}</Link>
        </p>
      )}
      {picture == null ? <>{identity}{children}</> : (
        // With the name where there is room: the name, status and identity facts in one column and the picture just
        // after it, so neither the far edge nor the picture's height sets the header apart. On a phone
        // the name and the picture share the first row while they fit (a wide picture goes under), and the identity
        // facts take the line below (the facts' column dissolves into the row and they go last).
        <div className="@container min-w-0">
          <div className="flex min-w-0 items-start gap-x-6 narrow:flex-wrap narrow:gap-x-4 narrow:gap-y-2">
            <div className="min-w-0 narrow:contents">
              {identity}
              {children != null && children !== false && <div className="min-w-0 narrow:order-last narrow:basis-full">{children}</div>}
            </div>
            <div className="flex min-w-0 shrink-0 flex-col">{picture}</div>
          </div>
        </div>
      )}
      {actions !== undefined && actions !== null && actions !== false && (
        <div role="group" aria-label={`Actions for ${title}`} className="mt-2 flex min-w-0 flex-wrap items-center gap-3">
          {actions}
        </div>
      )}
      {links.length > 0 && (
        <nav aria-label={`Other pages of ${title}`} className="mt-2 flex flex-wrap gap-3 text-sm">
          {links.map((link) => (
            <Link key={link.href} href={link.href}>{link.text}</Link>
          ))}
        </nav>
      )}
    </header>
  );
}
