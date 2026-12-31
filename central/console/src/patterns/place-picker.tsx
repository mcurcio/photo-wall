import { Button } from "../ui/button";

export interface PlacePickerProps {
  label: string;
  /** What is in the middle ("Frame"). */
  middle: string;
  disabled: boolean;
  /** Degrees clockwise from above, as you face it. */
  onPick: (degrees: number) => void;
}

const PLACES = [
  { at: 315, words: "Above, to the left", mark: "↖" }, { at: 0, words: "Above", mark: "↑" },
  { at: 45, words: "Above, to the right", mark: "↗" }, { at: 270, words: "To the left", mark: "←" }, null,
  { at: 90, words: "To the right", mark: "→" }, { at: 225, words: "Below, to the left", mark: "↙" },
  { at: 180, words: "Below", mark: "↓" }, { at: 135, words: "Below, to the right", mark: "↘" },
] as const;

/** PlacePicker: eight places round a thing on the wall; one press says where something is, as you face it. */
export function PlacePicker({ label, middle, disabled, onPick }: PlacePickerProps) {
  return (
    <div role="group" aria-label={label} className="grid w-full max-w-sm grid-cols-3 gap-2">
      {PLACES.map((place) => place === null ? (
        <span key="middle" className="flex items-center justify-center rounded-input border border-line-input text-sm text-muted">{middle}</span>
      ) : (
        <Button key={place.at} aria-label={place.words} disabled={disabled} className="min-h-16 px-0 text-xl" onClick={() => onPick(place.at)}>
          <span aria-hidden="true">{place.mark}</span>
        </Button>
      ))}
    </div>
  );
}
