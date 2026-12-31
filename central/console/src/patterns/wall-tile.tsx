import type * as React from "react";

import type { Severity } from "../design/tokens";
import { cn } from "../ui/cn";
import { Menu, type MenuItem } from "../ui/menu";
import { StatusChip } from "../ui/status-chip";

export interface WallTileProps {
  /** The Frame's name: the tile's heading and its link's words. */
  name: string;
  /** The Frame's page: a tap anywhere on the tile but its menu opens it. */
  href: string;
  /** Called on a plain tap, before the link is followed (the page it leads to takes focus). */
  onOpen?: (event: React.MouseEvent<HTMLAnchorElement>) => void;
  /** Its status, already judged and worded: the one chip. */
  chip: { severity: Severity; label: string };
  /** What it is doing, in one line ("Evenings · until 23:00"); none: nothing is said. */
  line: string | null;
  /** The last read is not current: the tile is drawn sunk and dashed and says since when ("Can't tell since 21:04"). */
  stale?: string;
  /** What else it leads to; none for a Frame still in setup. `label`
   * names the "More" button for its Frame, and holds the word More ("More actions for Hall"). */
  menu?: { label: string; items: readonly MenuItem[]; as?: "auto" | "popup" | "sheet" };
  /** A request in progress on this Frame, drawn under its line: an `AckBadge`, or an inline `ProblemCard`. */
  ask?: React.ReactNode;
  /** What the Frame presents (a fluid `FrameTile`), drawn per UX.md: above the words, edge to edge; or, on a wall
   * drawn to scale (`WallMap`'s `data-scaled`), filling the tile's box with the words on a compact opaque strip
   * along its foot (the name and chip on one row where they fit, the line beside the request), so the photo's
   * middle stays in view, and the menu on an opaque round backing at the top right. None (a Frame in setup): the
   * tile as without one. */
  picture?: React.ReactNode;
}

// On a wall drawn to scale (WallMap marks it `data-scaled` on its `group/map`), a tile with a picture stacks the
// picture and the words in one grid cell: the picture fills the box, the words are an opaque strip at its foot.
// The strip is compact, so the photo stays the tile's subject: its words flow in a row that wraps (the name and the
// chip side by side, then the line and the request side by side, each where it fits), tighter padding, one line.
const SCALED_PICTURE = cn(
  "col-start-1 row-start-1 overflow-hidden rounded-t-card group-data-scaled/map:size-full group-data-scaled/map:rounded-card",
  // Alone on its row (WallMap `data-lone`): the picture at the width of the tiles above, its words beside it.
  "group-data-lone/lone:w-1/2 group-data-lone/lone:shrink-0 group-data-lone/lone:rounded-l-card group-data-lone/lone:rounded-tr-none",
);
const SCALED_WORDS = cn(
  "col-start-1 row-start-1 group-data-scaled/map:self-end group-data-scaled/map:rounded-b-card",
  "group-data-scaled/map:border-t group-data-scaled/map:border-line",
  "group-data-scaled/map:flex-row group-data-scaled/map:flex-wrap group-data-scaled/map:items-center",
  "group-data-scaled/map:gap-x-2 group-data-scaled/map:gap-y-1 group-data-scaled/map:px-2.5 group-data-scaled/map:py-2",
);
const SCALED_LINE = "group-data-scaled/map:line-clamp-1";
const SCALED_MENU = cn(
  "group-data-scaled/map:absolute group-data-scaled/map:top-1 group-data-scaled/map:right-1 group-data-scaled/map:m-0",
  "group-data-scaled/map:rounded-pill group-data-scaled/map:bg-surface-raised",
);

/**
 * WallTile (design language §4): one Frame on a wall, read-only: its name, its status chip, what
 * it is doing in one line and where else it leads behind three dots ("More actions for Hall"). The whole tile opens the Frame's page
 * (its name is the link, stretched over the tile); the menu sits above that. Its status is the
 * chip's words, never a colour of the tile, and a tile whose read is not current is sunk and dashed
 * with since when, never drawn as if it were. A request asked of the Frame from here shows under its line
 * (`ask`), above the tile's link, so its Try again can be pressed. What the Frame presents (`picture`) sits above
 * the words, or, to scale, fills the tile with the words on a compact strip at its foot; a tap on it opens the
 * Frame's page too.
 */
export function WallTile({ name, href, onOpen, chip, line, stale, menu, ask, picture }: WallTileProps) {
  const pictured = picture != null;
  return (
    <div
      role="group"
      aria-label={name}
      className={cn(
        "relative flex min-w-0 flex-col rounded-card border text-sm text-text focus-within:border-line-input",
        pictured && "group-data-lone/lone:flex-row", pictured && "group-data-scaled/map:grid group-data-scaled/map:grid-cols-1 group-data-scaled/map:grid-rows-1",
        // Not current: sunk and dashed, never a severity colour and never fainter text.
        stale === undefined ? "border-line bg-surface-raised" : "border-dashed border-line-input bg-surface-sunken",
      )}
    >
      {pictured && <div className={SCALED_PICTURE}>{picture}</div>}
      <div className={cn("flex min-w-0 grow flex-col gap-1.5 p-3", pictured && SCALED_WORDS, pictured && (stale === undefined
        ? "group-data-scaled/map:bg-surface-raised" : "group-data-scaled/map:bg-surface-sunken"))}>
        <div className="flex min-w-0 items-start justify-between gap-2">
          <a
            href={href}
            onClick={onOpen}
            className={cn(
              "min-w-0 font-medium wrap-anywhere text-text no-underline after:absolute after:inset-0 after:rounded-card",
              "focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2",
              "focus-visible:after:outline-focus",
            )}
          >
            {name}
          </a>
          {menu !== undefined && menu.items.length > 0 && (
            <span className={cn("relative z-10 -my-3 -mr-3 shrink-0", pictured && SCALED_MENU)}>
              <Menu label={menu.label} items={menu.items} as={menu.as} face="dots" />
            </span>
          )}
        </div>
        <span className="flex min-w-0 flex-wrap items-center gap-1.5">
          <StatusChip severity={chip.severity}>{chip.label}</StatusChip>
        </span>
        {line !== null && (
          <span className={cn("line-clamp-2 min-w-0 text-xs wrap-anywhere text-muted", pictured && SCALED_LINE)}>
            {line}
          </span>
        )}
        {stale !== undefined && <span className="text-xs text-muted">{stale}</span>}
        {ask != null && <div className="relative z-10 min-w-0">{ask}</div>}
      </div>
    </div>
  );
}
