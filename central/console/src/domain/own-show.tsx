import { CONSTANTS, type OwnShowChoice, type OwnShowView } from "../generated/contract";
import { FactRow, Note } from "../patterns/fact-row";
import { SettingRow } from "../patterns/setting-row";
import { Select } from "../ui/select";

export const SOURCE_LABEL = "Photo source";
export const SECONDS_LABEL = "Each photo shows for";

/** The value of the choice "None" (no source is named so: a ref always holds its name). */
const NONE = "";

/** How long a photo may show, in the picker; another saved length is added to them. */
const LENGTHS = [15, 30, 60, 120, 300, 600, 1800, 3600, 21600, 86400] as const;
const DEFAULT_SECONDS = CONSTANTS.OWN_SECONDS_DEFAULT;

/** "15 s", "2 min", "1 h", "90 s". */
export function photoLength(seconds: number): string {
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  return seconds % 60 === 0 ? `${seconds / 60} min` : `${seconds} s`;
}

export interface SourceChoice {
  ref: string;
  name: string;
}

/** What is being saved, or how the last save went, by its row's label. */
export type OwnShowSaving = { label: string; state: "saving" | "saved" | "error"; error?: string } | null;

/** How the Node gets on, in one line; null: nothing to say while it has no show of its own. */
export function ownShowState({ choice, held }: Pick<OwnShowView, "choice" | "held">, feeding: boolean): string | null {
  if (choice === null) return held !== null && !held.told ? "Not taken off the Node yet" : null;
  if (!feeding) return "Waits: this Node feeds no Frame";
  if (held === null) return "Not reported. An older version cannot do this";
  if (!held.told) return "Not sent to the Node yet";
  const photos = `${held.photos} photo${held.photos === 1 ? "" : "s"}`;
  const kept = held.photos > 0 ? ` It keeps showing ${photos}.` : "";
  switch (held.state) {
    case "holding": return `Holds ${photos}`;
    case "looking": return "Fetching its first photos";
    case "none-found": return `No photo of this source suits its Frames.${kept}`;
    case "unreachable": return `Can't reach the photo library.${kept}`;
    case "refused": return `The photo library refused its key.${kept}`;
    case "no-setup": return "Not sent to the Node yet";
  }
}

export interface OwnShowProps {
  view: OwnShowView;
  /** The saved Photo sources, by name. */
  sources: readonly SourceChoice[];
  /** The Node feeds a Frame. */
  feeding: boolean;
  saving: OwnShowSaving;
  onChange: (choice: OwnShowChoice | null, label: string) => void;
}

/**
 * A Node's own show (decision 0063; settings #162, #163): the photo source it fetches from the photo library by
 * itself, how long each photo shows, and how it gets on by its own word. Saved on change. The page reads and
 * writes; this is what a story draws.
 */
export function OwnShow({ view, sources, feeding, saving, onChange }: OwnShowProps) {
  const { choice, held } = view;
  const row = (label: string) => (saving?.label === label ? saving : { state: "idle" as const, error: undefined });
  // A source saved again since the page read its list is still the one chosen, under its name.
  const listed = choice === null || sources.some((each) => each.ref === choice.source_ref) ? sources
    : [{ ref: choice.source_ref, name: view.source_name ?? choice.source_ref }, ...sources];
  const lengths = choice === null || LENGTHS.some((each) => each === choice.seconds) ? [...LENGTHS]
    : [...LENGTHS, choice.seconds].sort((a, b) => a - b);
  const state = ownShowState(view, feeding);
  const source = row(SOURCE_LABEL);
  const seconds = row(SECONDS_LABEL);
  return (
    <>
      <SettingRow
        kind="equipment" belongsTo="node" actsOn="node" label={SOURCE_LABEL}
        help="What this Node shows when nothing else plays on its Frames, with or without Central. It fetches the photos from the photo library itself."
        defaultLabel="Default: None"
        onReset={choice === null ? undefined : () => onChange(null, SOURCE_LABEL)}
        state={source.state} error={source.error}
        control={(
          <Select width="fit" value={choice?.source_ref ?? NONE}
            options={[{ value: NONE, label: "None" }, ...listed.map((each) => ({ value: each.ref, label: each.name }))]}
            onChange={(ref) => onChange(ref === NONE ? null
              : { source_ref: ref, seconds: choice?.seconds ?? DEFAULT_SECONDS }, SOURCE_LABEL)} />
        )}
      />
      {sources.length === 0 && choice === null && <Note>No Photo source is saved yet. Add one on Sources.</Note>}
      {choice !== null && (
        <SettingRow
          kind="equipment" belongsTo="node" actsOn="node" label={SECONDS_LABEL}
          defaultLabel={`Default: ${photoLength(DEFAULT_SECONDS)}`}
          onReset={choice.seconds === DEFAULT_SECONDS ? undefined
            : () => onChange({ ...choice, seconds: DEFAULT_SECONDS }, SECONDS_LABEL)}
          state={seconds.state} error={seconds.error}
          control={(
            <Select value={String(choice.seconds)}
              options={lengths.map((each) => ({ value: String(each), label: photoLength(each) }))}
              onChange={(next) => onChange({ ...choice, seconds: Number(next) }, SECONDS_LABEL)} />
          )}
        />
      )}
      {state !== null && (
        <FactRow label="Now" tone={held === null ? "unknown" : "reported"}>{state}</FactRow>
      )}
    </>
  );
}
