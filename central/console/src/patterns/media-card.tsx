import type * as React from "react";

import { cn } from "../ui/cn";
import { Link } from "../ui/link";
import { Menu, type MenuProps } from "../ui/menu";
import { useHeadingTag } from "../ui/section";
import { Split } from "../ui/split";
import { HealthBadge, type Verdict } from "./health-badge";

/** One photo of a card's mosaic: Central's thumbnail and what it shows, in words. */
export interface MosaicPhoto { key: string; src: string; alt: string }

/** A card that can be chosen: a checkbox (any of several) or a radio (one of them). */
export interface CardChoice {
  type: "checkbox" | "radio";
  /** The radio group's name; unused for a checkbox. */
  name?: string;
  checked: boolean;
  /** The chosen thing's key, as the form reads it. */
  value: string;
  onChange: (checked: boolean) => void;
  /** The control's accessible name ("Choose garden"). */
  label: string;
}

export interface MediaCardProps {
  /** The card's name: its heading and, without `name`, its article's accessible name. */
  title: string;
  /** Its accessible name, where the heading alone does not say what kind of thing it is ("Scene evenings"). */
  name?: string;
  /** `tile` (default): the photos above the words, for a list to browse. `row`: one square photo beside the
   * words, for a list to choose from or a thing on the move, so more of them fit a phone. */
  layout?: "tile" | "row";
  /** Where the title leads (the thing's editor); without it the title is plain text. */
  href?: string;
  /** Up to four photos of it; none draws an empty well with `emptyText`. */
  mosaic: readonly MosaicPhoto[];
  emptyText?: string;
  /** Its count line ("2,301 photos · 14 videos"). */
  line: string;
  /** What it holds, one line each ("Anna and Ben · last 3 years · no screenshots"). */
  detail?: string | readonly string[];
  /** Its status, drawn by the one chip; status colour stays inside it. */
  verdict?: Verdict | null;
  /** A receipt or a note under the line, announced when it changes. */
  note?: React.ReactNode;
  /** Its overflow actions. */
  menu?: MenuProps;
  /** The card is a choice in a form. */
  choice?: CardChoice;
  /** What stands under the card, outside its choice: how its photos fit the Frames, or its actions. */
  footer?: React.ReactNode;
}

/**
 * MediaCard (design language §4, T2's card): a thing made of photos (a Photo source) as a card:
 * a four-photo mosaic (one photo alone drawn whole), its name, its count, its status chip and its overflow actions; or, in a
 * form, a choice with a checkbox or a radio. Immich's album card is the model.
 */
export function MediaCard({ title, name = title, layout = "tile", href, mosaic, emptyText = "No photos yet", line, detail, verdict = null, note, menu, choice, footer }: MediaCardProps) {
  const Heading = useHeadingTag(3);     // a level below its page's or section's heading (`HeadingLevel`)
  const row = layout === "row";
  const shown = mosaic.slice(0, row ? 1 : 4);
  const details = detail === undefined ? [] : typeof detail === "string" ? [detail] : detail;
  const content = (
    <>
      <div
        className={cn(
          "grid min-w-0 gap-0.5 overflow-hidden rounded-input bg-surface-sunken",
          row ? "aspect-square w-20 shrink-0" : "aspect-video",
          shown.length > 1 ? "grid-cols-2" : "grid-cols-1",
        )}
      >
        {shown.length === 0 ? (
          <span className="flex items-center justify-center p-2 text-xs text-muted">{emptyText}</span>
        ) : shown.map((photo) => (
          // One photo is drawn whole, never cropped, so it is recognisable (the Never show list); a mosaic fills.
          <img key={photo.key} src={photo.src} alt={photo.alt} loading="lazy"
            className={cn("size-full min-h-0", shown.length === 1 && !row ? "object-contain" : "object-cover",
              shown.length === 3 && photo === shown[0] ? "row-span-2" : "")} />
        ))}
      </div>
      <Split align="start" action={(
        <>
          {choice ? (
            <input
              type={choice.type}
              name={choice.name}
              value={choice.value}
              checked={choice.checked}
              aria-label={choice.label}
              onChange={(event) => choice.onChange(event.target.checked)}
              className="mt-1 size-5 shrink-0 cursor-pointer accent-accent"
            />
          ) : null}
          {menu ? <Menu label={menu.label} items={menu.items} /> : null}
        </>
      )}>
        <div className="flex min-w-0 flex-col gap-1">
          <Heading className="m-0 text-base font-medium wrap-anywhere text-text">
            {href ? <Link href={href}>{title}</Link> : title}
          </Heading>
          <span className="text-sm text-muted">{line}</span>
          {details.map((words) => <span key={words} className="text-sm wrap-anywhere text-text">{words}</span>)}
          {verdict !== null && <HealthBadge verdict={verdict} />}
          {note ? <div role="status" className="text-sm text-muted">{note}</div> : null}
        </div>
      </Split>
    </>
  );
  const frame = cn(
    "flex min-w-0 flex-col gap-2 rounded-card border bg-surface-raised p-3",
    choice?.checked ? "border-accent" : "border-line",
  );
  const inside = cn("flex min-w-0", row ? "items-start gap-3" : "flex-col gap-2");
  return (
    <article aria-label={name} className={frame}>
      {/* The whole card chooses: a press anywhere on it toggles its control. */}
      {choice ? <label className={cn(inside, "cursor-pointer")}>{content}</label> : <div className={inside}>{content}</div>}
      {footer}
    </article>
  );
}

/** MediaCardAdd: the last card of a list, which makes a new one ("New Photo source"). */
export function MediaCardAdd({ label, onAdd }: { label: string; onAdd: () => void }) {
  return (
    <button
      type="button"
      onClick={onAdd}
      className={
        "flex min-h-32 w-full cursor-pointer items-center justify-center rounded-card border border-dashed border-line-input "
        + "bg-transparent p-3 font-sans text-sm font-medium text-accent hover:bg-accent-tint "
        + "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      }
    >
      {`+ ${label}`}
    </button>
  );
}

/** MediaCardList: cards in a grid, one column on a phone, up to three on a wide screen; `rows` (cards laid
 * out as rows) one under the other, two abreast on a wide one. */
export function MediaCardList({ label, rows = false, children }: { label: string; rows?: boolean; children: React.ReactNode }) {
  return (
    <ul aria-label={label} className={cn("m-0 grid min-w-0 list-none grid-cols-1 gap-3 p-0",
      rows ? "items-start xl:grid-cols-2" : "sm:grid-cols-2 xl:grid-cols-3")}>
      {children}
    </ul>
  );
}

/** MediaCardListItem: one card's place in a MediaCardList. */
export function MediaCardListItem({ children }: { children: React.ReactNode }) {
  return <li className="min-w-0">{children}</li>;
}
