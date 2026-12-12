/**
 * What the Player could not do with a photo it was told to show, for the HDMI port the Frame is on
 * (decision 0038, N3): the newest such report, worded as evidence under the port's Details. An unknown
 * code says one safe sentence and is never shown. Pure.
 */
import { ageAt, formatAge } from "../health.js";

const CODES = {
  capacity: "The Player could not prepare a photo or video within what its Node can do at once. "
    + "Use fewer videos at the same time, or lighter ones.",
  decode: "The Player could not decode a photo or video. Check that it opens in your photo library, or leave it out.",
  download: "The Player could not secure a photo or video. Check the Node's storage and its network to Central.",
  integrity: "The Player could not use its copy of a photo or video: the copy was damaged. "
    + "If this stays, check the Node's storage.",
} as const;

const UNKNOWN = "The Player could not get a photo or video ready. See Player and Node above for what is wrong.";

export function readinessWords(code: string | null): string {
  return code !== null && Object.hasOwn(CODES, code) ? CODES[code as keyof typeof CODES] : UNKNOWN;
}

/** One current failure as the snapshot serves it (`readinessDiagnostics`). */
interface ReadinessRow { frame_id: string; output_id: string; failure_code: string; received_at: number }

export interface ReadinessFailure {
  text: string;
  /** How long ago Central received it, by Central's clock: "2 min"; null: not told. */
  age: string | null;
}

/** The newest failure the Player reported for this Frame on this port; null: none. */
export function readinessFailure(snapshot: object | null, frameId: string, outputId: string): ReadinessFailure | null {
  const read = snapshot as { readAt?: number; readinessDiagnostics?: readonly ReadinessRow[] } | null;
  const rows = (read?.readinessDiagnostics ?? []).filter((row) => row.frame_id === frameId && row.output_id === outputId);
  if (rows.length === 0) return null;
  const newest = rows.reduce((best, row) => (row.received_at > best.received_at ? row : best));
  const age = ageAt(read?.readAt, newest.received_at);
  return { text: readinessWords(newest.failure_code), age: Number.isFinite(age) ? formatAge(Math.max(0, age)) : null };
}
