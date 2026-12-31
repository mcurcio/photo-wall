import { Button } from "../ui/button";

export interface SquarePickerProps {
  label: string;
  /** Each square's value, in reading order as the Frame shows them. */
  squares: readonly number[];
  disabled: boolean;
  onPick: (square: number) => void;
}

/** SquarePicker: the squares the Frame shows, in the same places (eight side by side, central/frame_setup/drawings.py `ROW`), numbered in reading order; press the one
 * seen. It never draws their shade: that is judged on the Frame. */
export function SquarePicker({ label, squares, disabled, onPick }: SquarePickerProps) {
  return (
    <div role="group" aria-label={label} className="grid max-w-xl grid-cols-8 gap-1.5">
      {squares.map((square, index) => (
        <Button key={square} aria-label={`Square ${index + 1}`} disabled={disabled} className="h-11 min-w-0 px-0"
          onClick={() => onPick(square)}>
          {index + 1}
        </Button>
      ))}
    </div>
  );
}
