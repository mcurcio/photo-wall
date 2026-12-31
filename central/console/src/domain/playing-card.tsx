import { MediaCard, type MosaicPhoto } from "../patterns/media-card";
import { FactRow, Note } from "../patterns/fact-row";
import { playing as playingWords, PLAYING } from "../showWords.js";
import { Button } from "../ui/button";
import { Disclosure } from "../ui/disclosure";
import { ActionRow, Stack } from "../ui/stack";
import { frameList } from "./fed-frame";
import { onFrames } from "./scene-card";

/** One served Run as a row (showState.js `runRows`): what the card says of it. */
export interface PlayingRow {
  run: { run_id: string; scene_id: string; priority: number; phase: string };
  /** When it started and what started it: "Started 5 min ago by Schedule Evenings". */
  started: string;
  status: string;
  finishing: boolean;
  /** How it ends by itself, when it plays once. */
  cycle: string | null;
  protection: string | null;
  frames: readonly string[];
  children: readonly PlayingRow[];
}

export interface PlayingCardProps {
  row: PlayingRow;
  snapshot: object | null;
  photos: readonly MosaicPhoto[] | null;
  onFinish: () => void;
  onStop: (event: { currentTarget: Element }) => void;
}

const list = (snapshot: object | null, frames: readonly string[]) =>
  frames.length === 0 ? "no Frame" : frameList(snapshot, frames);

/** A Scene another one started, in one line: "intro · Running · on Hall". */
const childLine = (row: PlayingRow, snapshot: object | null): string =>
  [row.run.scene_id, row.status, `on ${list(snapshot, row.frames)}`, row.cycle].filter(Boolean).join(" · ");

/**
 * PlayingCard: one Scene playing now: its photo, the Frames it plays on, what started it and when, and the
 * two ways to end it. What only explains Central's choice (its priority, what it protects, the Scenes it
 * started) is under Details.
 */
export function PlayingCard({ row, snapshot, photos, onFinish, onStop }: PlayingCardProps) {
  const { run } = row;
  const said = { scene: run.scene_id, frames: list(snapshot, row.frames) };
  return (
    <MediaCard
      title={run.scene_id}
      name={`Scene ${run.scene_id}`}
      layout="row"
      mosaic={photos ?? []}
      emptyText=""
      line={row.started}
      detail={[onFrames(snapshot, row.frames), ...(row.cycle === null ? [] : [row.cycle])]}
      verdict={row.finishing ? { severity: "notice", label: PLAYING.finishing, receipt: null } : { severity: "ok", label: PLAYING.playing, receipt: null }}
      footer={(
        <Stack>
          <ActionRow>
            <Button aria-label={playingWords("finishCard", said)} disabled={row.finishing} onClick={onFinish}>{PLAYING.finish}</Button>
            <Button variant="ghost" aria-label={playingWords("stopCard", said)} onClick={onStop}>{PLAYING.stop}</Button>
          </ActionRow>
          <Disclosure summary="Details">
            <FactRow label="State" tone="reported">{row.status}</FactRow>
            <FactRow label="Priority" tone="set">{`priority ${run.priority}`}</FactRow>
            {row.protection !== null && <FactRow label="Protection" tone="set">{row.protection}</FactRow>}
            {row.children.map((child) => (
              <FactRow key={child.run.run_id} label="Scene it started" tone="reported">{childLine(child, snapshot)}</FactRow>
            ))}
          </Disclosure>
        </Stack>
      )}
    />
  );
}

/** What ended in the last day, latest first, one line each: "iceland-trip · Cancelled at 14:03 · Hall". */
export function EndedLines({ rows, snapshot }: { rows: readonly PlayingRow[]; snapshot: object | null }) {
  if (rows.length === 0) return null;
  return (
    <Disclosure summary={playingWords("ended", { count: rows.length })}>
      {rows.map((row) => (
        <Note key={row.run.run_id}>
          {[row.run.scene_id, row.started, row.status, list(snapshot, row.frames), row.protection].filter(Boolean).join(" · ")}
        </Note>
      ))}
    </Disclosure>
  );
}
