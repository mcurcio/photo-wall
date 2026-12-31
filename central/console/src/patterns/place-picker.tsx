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
  { at: 315, words: "Above, to the left" }, { at: 0, words: "Above" },
  { at: 45, words: "Above, to the right" }, { at: 270, words: "To the left" }, null,
  { at: 90, words: "To the right" }, { at: 225, words: "Below, to the left" },
  { at: 180, words: "Below" }, { at: 135, words: "Below, to the right" },
] as const;

/** Drawn, not typed: a phone shows the slanted arrow characters as emoji. */
function Arrow({ degrees }: { degrees: number }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className="size-6" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 20V4M6 10l6-6 6 6" transform={`rotate(${degrees} 12 12)`} />
    </svg>
  );
}

/** PlacePicker: eight places round a thing on the wall; one press says where something is, as you face it. */
export function PlacePicker({ label, middle, disabled, onPick }: PlacePickerProps) {
  return (
    <div role="group" aria-label={label} className="grid w-full max-w-sm grid-cols-3 gap-2">
      {PLACES.map((place) => place === null ? (
        <span key="middle" className="flex items-center justify-center rounded-input border border-line-input text-sm text-muted">{middle}</span>
      ) : (
        <Button key={place.at} aria-label={place.words} disabled={disabled} className="min-h-16 px-0" onClick={() => onPick(place.at)}>
          <Arrow degrees={place.at} />
        </Button>
      ))}
    </div>
  );
}
