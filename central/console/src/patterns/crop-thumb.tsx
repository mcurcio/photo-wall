import { useId } from "react";

import { cn } from "../ui/cn";

/** One photo drawn as a Frame would show it: the data a CropThumb or a FrameTile draws. */
export interface CropView {
  key: string;
  /** Central's own same-origin thumbnail URL. */
  src: string;
  /** What the photo is, in words ("Photo, 3:2"). */
  alt: string;
  /** The photo's own pixel size (upright, edited): it is drawn at this ratio. */
  width: number;
  height: number;
  /** The Frame's shape (width / height): the window's. */
  aspect: number;
  /** Where the window sits on the photo's free axis: 0 left or top, 1 right or bottom. */
  offset: number;
  /** The verdict in words ("fits", "a face would be cut"): read after `alt`. */
  verdict: string;
  /** The Frame would not show it: its window is drawn dashed. */
  refused?: boolean;
  video?: boolean;
}

/** The window as fractions of the photo (x, y, width, height). Drawing only: the window's one
 * home is contracts/photo_crop.py `crop_window`, which Central and the Player use; this draws
 * the same arithmetic for the offset Central chose, and judges nothing. */
export function windowOf(view: Pick<CropView, "width" | "height" | "aspect" | "offset">): [number, number, number, number] {
  const ratio = view.width / view.height;
  if (ratio > view.aspect) {
    const w = view.aspect / ratio;
    return [view.offset * (1 - w), 0, w, 1];
  }
  if (ratio < view.aspect) {
    const h = ratio / view.aspect;
    return [0, view.offset * (1 - h), 1, h];
  }
  return [0, 0, 1, 1];
}

export interface CropThumbProps {
  sample: CropView;
  /** Its height in pixels; its width follows the photo's ratio (capped at twice the height). */
  height?: number;
  /** Opens the photo (its sheet); without it the thumbnail is a picture only. */
  onOpen?: () => void;
}

/**
 * CropThumb (design language §4, follow-ups C1): a photo at its own ratio with the Frame's
 * window drawn on it, the kept part clear and the cut-away dimmed (Immich's crop tool look). A
 * window the Frame would not show is dashed. The window sits where Central put it, so what you
 * see is what the Frame would show.
 */
export function CropThumb({ sample, height = 96, onOpen }: CropThumbProps) {
  const clip = useId();
  const ratio = sample.width / sample.height;
  const shownWidth = Math.round(height * Math.min(ratio, 2));
  const W = 100 * ratio;
  const H = 100;
  const [x, y, w, h] = windowOf(sample);
  const label = `${sample.alt}, ${sample.verdict}`;
  const picture = (
    <svg role="img" aria-label={label} width={shownWidth} height={height} viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="xMidYMid slice" className="block rounded-input bg-surface-sunken">
      <defs>
        <clipPath id={clip}>
          <rect x={0} y={0} width={W} height={H} />
        </clipPath>
      </defs>
      <g clipPath={`url(#${clip})`}>
        <image href={sample.src} x={0} y={0} width={W} height={H} preserveAspectRatio="none" />
        <path
          fillRule="evenodd"
          className="fill-surface opacity-70"
          d={`M0 0H${W}V${H}H0Z M${x * W} ${y * H}h${w * W}v${h * H}h${-w * W}Z`}
        />
        <rect x={x * W} y={y * H} width={w * W} height={h * H}
          className="fill-none stroke-text" strokeWidth={1.5} vectorEffect="non-scaling-stroke"
          strokeDasharray={sample.refused ? "4 3" : undefined} />
      </g>
      {sample.video ? (
        <text x={W - 3} y={H - 5} textAnchor="end" className="fill-text text-xs">Video</text>
      ) : null}
    </svg>
  );
  if (onOpen === undefined) return picture;
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`Open ${label}`}
      className={cn(
        "cursor-pointer rounded-input border-0 bg-transparent p-0",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
      )}
    >
      {picture}
    </button>
  );
}

/** A photo whose window is stated by whoever draws it (decision 0039: the Player's own `window`): left, top,
 * right and bottom in fractions of the photo. Drawn as stated, never worked out here. */
export interface StatedView {
  key: string;
  /** Central's own same-origin thumbnail URL (or the picture already loaded from it). */
  src: string;
  /** What the photo is, in words. */
  alt: string;
  window: readonly [number, number, number, number];
}

/** The part of the photo a lead shows, as (x, y, width, height) fractions: stated, or Central's offset drawn. */
function leadWindow(lead: CropView | StatedView): [number, number, number, number] {
  if ("window" in lead) {
    const [left, top, right, bottom] = lead.window;
    return [left, top, right - left, bottom - top];
  }
  return windowOf(lead);
}

/** Why a FrameTile holds no photo: `unknown`, nobody can tell (dashed); `nothing`, known to hold none (solid);
 * `loading`, the photo is on its way (a solid block that pulses unless less motion is asked). */
export type FrameTileEmpty = "unknown" | "nothing" | "loading";

export interface FrameTileProps {
  /** The Frame's shape (its output's width / height). */
  aspect: number;
  /** What it would show; null draws the empty Frame with `emptyText`. */
  lead: CropView | StatedView | null;
  /** Its height in pixels; its width follows its shape. Ignored when `fluid`. */
  height?: number;
  /** It fills its parent's width and takes its height from its shape; in a parent of a set height it fills that
   * too, its photo cut to cover it. Its parent draws its edge (a WallTile's border and corners): it draws none of
   * its own, and nobody-can-tell is a dashed outline inset in it. */
  fluid?: boolean;
  /** The tile's accessible name ("Hall, 9:16"). */
  label: string;
  emptyText?: string;
  /** Why there is no photo: dashed when nobody can tell (the default), solid when there is none. */
  empty?: FrameTileEmpty;
  /** What it shows is not current: the photo is drawn faded. */
  faded?: boolean;
  /** Decorative: hidden from assistive technology, where its group already names the Frame. */
  decorative?: boolean;
}

const NOTHING_FITS = "Nothing fits";

/** What a tile with no photo says on its drawing. A button around the tile starts its name with it, so the
 * name holds the words seen. */
export function tileWords({ lead, emptyText = NOTHING_FITS }: Pick<FrameTileProps, "lead" | "emptyText">): string {
  return lead === null && emptyText !== "" ? `${emptyText}. ` : "";
}

/**
 * FrameTile (follow-ups C1): a Frame drawn at its output's shape, filled with one photo cropped
 * as that Frame would crop it (its window scaled to fill the tile), or empty, saying why: dashed when
 * nobody can tell, solid when there is nothing. Fluid, it fills its box (a tile on Home), whose edge is the box's;
 * else it is `height` high, with its own edge.
 */
export function FrameTile({
  aspect, lead, height = 96, fluid = false, label, emptyText = NOTHING_FITS, empty = "unknown", faded = false,
  decorative = false,
}: FrameTileProps) {
  const clip = useId();
  const W = 100 * aspect;
  const H = 100;
  const width = Math.round(height * Math.min(aspect, 3));
  let image = null;
  if (lead !== null) {
    const [x, y, w, h] = leadWindow(lead);
    // The photo, scaled so its window fills the tile, and moved so the window sits on it.
    const photoW = W / w;
    const photoH = H / h;
    image = (
      <image href={lead.src} data-key={lead.key} x={-x * photoW} y={-y * photoH} width={photoW} height={photoH}
        preserveAspectRatio="none" className={faded ? "opacity-60" : undefined} />
    );
  }
  const words = lead === null && emptyText !== "" ? emptyText : null;
  const unknown = lead === null && empty === "unknown";
  // Why it holds no photo, on its drawing's root, so a reader (a browser test) asks which empty shape is drawn.
  const emptyKind = lead === null ? empty : undefined;
  const picture = (
    <svg role={decorative ? undefined : "img"} aria-hidden={decorative ? true : undefined} data-empty={fluid ? undefined : emptyKind}
      aria-label={decorative ? undefined : lead !== null ? `${label}: ${lead.alt}` : words === null ? label : `${label}: ${words}`}
      width={fluid ? undefined : width} height={fluid ? undefined : height} viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio={fluid ? "xMidYMid slice" : "xMidYMid meet"}
      className={cn("block shrink-0", fluid && "col-start-1 row-start-1 size-full")}>
      <defs>
        <clipPath id={clip}>
          <rect x={0} y={0} width={W} height={H} rx={fluid ? 0 : 3} />
        </clipPath>
      </defs>
      <g clipPath={`url(#${clip})`}>
        <rect x={0} y={0} width={W} height={H}
          className={cn("fill-surface-sunken", lead === null && empty === "loading" && "motion-safe:animate-pulse")} />
        {image}
      </g>
      {!fluid && (
        <rect x={0.5} y={0.5} width={W - 1} height={H - 1} rx={3}
          className="fill-none stroke-line-input" strokeWidth={1} vectorEffect="non-scaling-stroke"
          strokeDasharray={unknown ? "4 3" : undefined} />
      )}
      {!fluid && words !== null && width >= 64 ? (
        <text x={W / 2} y={H / 2} textAnchor="middle" dominantBaseline="middle"
          className="fill-muted text-xs">{words}</text>
      ) : null}
    </svg>
  );
  if (!fluid) return picture;
  // Fluid, the words are text at their own size over the drawing, never scaled with it: both in one grid cell,
  // nothing positioned, so what is drawn over the tile (WallTile's words strip) stays above it. Its edge is its
  // box's; nobody-can-tell is a dashed outline inset from that edge at its own size, never a second border on it.
  return (
    <div data-empty={emptyKind} className="grid size-full min-w-0 grid-cols-1 grid-rows-1">
      {picture}
      {unknown && (
        <span aria-hidden="true" className="col-start-1 row-start-1 m-2 rounded-input border border-dashed border-line-input" />
      )}
      {words !== null && (
        <span aria-hidden="true" className="col-start-1 row-start-1 self-center p-2 text-center text-xs text-muted">
          {words}
        </span>
      )}
    </div>
  );
}
