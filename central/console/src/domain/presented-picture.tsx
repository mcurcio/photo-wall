import { useRef } from "react";
import type * as React from "react";

import type { FrameStatus, Presenting } from "../generated/contract";
import { FrameTile, type StatedView } from "../patterns/crop-thumb";
import { Note } from "../patterns/fact-row";
import { instantWords } from "../timeWords.js";
import { useLoadedSrc } from "../ui/use-loaded-src";
import { thumbnailHref } from "./thumbnail";

/**
 * What a Frame presents now, as a picture (decision 0039; settings catalogue #106, shown and never set): the photo
 * its Node states it presents, at the Frame's shape and cut as the Player draws it (`presenting.window` at
 * `presenting.aspect`, drawn as stated: contracts/photo_crop.py is the one home of the crop rule). Never Central's
 * plan, never the next photo early, never a claim about what the panel lights up.
 */

/** Which picture a Frame gets: its presented photo, the known empty shape, the dashed unknown one, or none (setup). */
export type PresentedState = "presenting" | "nothing" | "unknown" | "setup";

/** The Frame's shape when nothing it presents names one and its size is not known: a landscape screen. */
const SHAPE_NOT_KNOWN = 16 / 9;

/** What a presented photo is called in words: the Player states no kind, so a video's still is a picture too. */
const PRESENTED_ALT = "a photo";

/** A photo of the Node's own queue (decision 0067): what Home reads names none of Central's pictures for it. */
const OWN_PHOTO = "A photo from the Node's queue";

/**
 * Which picture a Frame gets (departure 6 of the live map's console slice): pure, the one place the presented
 * fact becomes a state. A Frame in setup has no picture region; Can't tell draws the dashed shape whatever was
 * served (no last-known photo: only whether the Frame is available); else the presented photo, or the solid
 * shape of a Frame known to present nothing.
 */
export function presentedState(status: FrameStatus, presenting: Presenting | null | undefined): PresentedState {
  if (status.setup !== null) return "setup";
  if (status.word === "cant-tell") return "unknown";
  return presenting == null ? "nothing" : "presenting";
}

/** A Frame's shape (width over height) from its size as it hangs; null while that is not known. */
export function shapeOf(size: readonly [number, number] | null | undefined): number | null {
  return size == null || size[1] <= 0 ? null : size[0] / size[1];
}

export interface PresentedPictureProps {
  name: string;
  status: FrameStatus;
  presenting: Presenting | null | undefined;
  /** Home's read is not current: the last picture faded (UX.md, "Home's read not current"). */
  stale?: boolean;
  /** "tile": decorative, fills its box; "header": named ("What Hall presents now: a photo"), 96 px high, "Presented since 21:04". */
  place: "tile" | "header";
  now: number | null;
  /** The Frame's shape (width over height) while it presents nothing that names one: its size as it hangs. */
  shape?: number | null;
  /** A photo's picture address: Central's own (the default); the catalogue draws its own. */
  thumbnail?: (assetId: string) => string;
}

/** The header's picture height in pixels (UX.md: "96 px high at the Frame's shape"). */
const HEADER_HEIGHT = 96;

/**
 * PresentedPicture: a Frame's presented photo as a FrameTile. The photo changes only once the next one has loaded
 * (`useLoadedSrc`), so the tile never goes blank between two photos, and the old photo keeps its own cut until
 * then; a photo of the Node's own queue is said in words, and a picture Central cannot give says "Photo not available" in the Frame's shape.
 */
export function PresentedPicture({
  name, status, presenting, stale = false, place, now, shape = null, thumbnail = thumbnailHref,
}: PresentedPictureProps): React.ReactElement | null {
  const state = presentedState(status, presenting);
  const live = state === "presenting" ? (presenting as Presenting) : null;
  const own = live?.own === true;
  const loaded = useLoadedSrc(live === null || own ? null : thumbnail(live.asset_id));
  // The statement whose picture is drawn: the newest once its picture has loaded, the one before until then, and
  // none once the Frame presents nothing (with its picture, `useLoadedSrc` lets it go: never back after the gap).
  const drawn = useRef<Presenting | null>(null);
  if (live === null || own) drawn.current = null;
  else if (loaded.src !== null && !loaded.loading && !loaded.failed) drawn.current = live;
  if (state === "setup") return null;
  const shown = live === null || loaded.src === null ? null : loaded.loading ? drawn.current : live;
  const lead: StatedView | null = shown === null || loaded.src === null || loaded.failed ? null
    : { key: shown.asset_id, src: loaded.src, alt: PRESENTED_ALT, window: shown.window };
  const empty = state === "unknown" ? "unknown" : live !== null && loaded.loading && lead === null ? "loading" : "nothing";
  const aspect = shown?.aspect ?? live?.aspect ?? (shape !== null && shape > 0 ? shape : SHAPE_NOT_KNOWN);
  const missing = own ? OWN_PHOTO : live !== null && loaded.failed ? "Photo not available" : null;
  if (place === "tile") {
    return (
      <FrameTile fluid decorative aspect={aspect} lead={lead} label={name} empty={empty} faded={stale}
        emptyText={missing ?? ""} />
    );
  }
  const emptyText = missing ?? (state === "unknown" ? "Can't tell"
    : live === null ? "Nothing presented" : "");
  const since = (shown ?? live)?.since;
  return (
    <>
      <FrameTile aspect={aspect} lead={lead} height={HEADER_HEIGHT} label={`What ${name} presents now`} empty={empty}
        faded={stale} emptyText={emptyText} />
      {since !== undefined && <Note>{`Presented since ${instantWords(since, now)}`}</Note>}
    </>
  );
}
