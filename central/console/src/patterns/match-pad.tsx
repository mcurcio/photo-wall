import { Button } from "../ui/button";

export interface MatchPadProps {
  /** The pad's accessible name ("Make the screen match the card"). */
  label: string;
  /** Two tall buttons, the brighter over the dimmer, then any that ends it ("Gone"). */
  choices: readonly { choice: string; label: string }[];
  /** The Frame has not shown the last press yet. */
  disabled: boolean;
  /** How far it has closed in, 0 to 1. */
  narrowed: number;
  onPress: (choice: string) => void;
}

/**
 * MatchPad: two tall buttons to work by feel while looking at the wall. The screen does what the button
 * says; the step is the caller's. A thin line under them shows how close the end is. Dead until the last
 * press is shown, so two presses never count for one change. The arrow keys press them too.
 */
export function MatchPad({ label, choices, disabled, narrowed, onPress }: MatchPadProps) {
  const [up, down, ...rest] = choices;
  return (
    <div role="group" aria-label={label} className="flex min-w-0 flex-col gap-3"
      onKeyDown={(event) => {
        const pressed = event.key === "ArrowUp" ? up : event.key === "ArrowDown" ? down : undefined;
        if (pressed === undefined) return;
        event.preventDefault();
        if (!disabled) onPress(pressed.choice);
      }}>
      {[up, down].map((each) => (
        <Button key={each.choice} aria-disabled={disabled} className="h-40 w-full text-xl aria-disabled:opacity-60"
          onClick={() => { if (!disabled) onPress(each.choice); }}>
          {each.label}
        </Button>
      ))}
      {rest.map((each) => (
        <Button key={each.choice} aria-disabled={disabled} className="w-full py-4 text-base aria-disabled:opacity-60"
          onClick={() => { if (!disabled) onPress(each.choice); }}>
          {each.label}
        </Button>
      ))}
      <div role="progressbar" aria-label="How close" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(narrowed * 100)}
        className="h-1 overflow-hidden rounded-pill bg-surface-input">
        <svg aria-hidden="true" viewBox="0 0 1 1" preserveAspectRatio="none" className="block size-full">
          <rect width={narrowed} height="1" className="fill-accent" />
        </svg>
      </div>
    </div>
  );
}
