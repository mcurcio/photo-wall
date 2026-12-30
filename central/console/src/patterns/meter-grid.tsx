import { cva } from "class-variance-authority";

import { cn } from "../ui/cn";

/** A cell's shade: its brightness in five steps, or clipped (too bright to read). */
const cell = cva("size-full min-h-3 rounded-none focus-visible:outline-2 focus-visible:outline-focus", {
  variants: {
    shade: {
      0: "bg-surface-sunken",
      1: "bg-text opacity-25",
      2: "bg-text opacity-50",
      3: "bg-text opacity-75",
      4: "bg-text",
      clipped: "bg-notice",
    },
    chosen: { true: "outline-2 outline-accent", false: "" },
  },
});

function shadeOf(value: number | null): 0 | 1 | 2 | 3 | 4 | "clipped" {
  if (value === null) return "clipped";
  return Math.min(4, Math.max(0, Math.round(value * 4))) as 0 | 1 | 2 | 3 | 4;
}

export interface MeterGridProps {
  /** What the picture shows, for a screen reader ("What the meter sees"). */
  label: string;
  /** The picture as rows of cells, top left first: each a brightness 0..1, or null when clipped. */
  rows: readonly (readonly (number | null)[])[];
  /** The chosen cells, by index (row × columns + column). */
  chosen: ReadonlySet<number>;
  onToggle: (index: number) => void;
  disabled?: boolean;
}

/**
 * MeterGrid (design language §4): a coarse picture from a camera as a grid of cells the person taps
 * to choose some (the grey card's place on the meter's picture). Each cell is a toggle button,
 * shaded in five steps by its brightness, a clipped cell in the notice colour; chosen cells are
 * outlined in the accent. Knows nothing of what the cells are for.
 */
export function MeterGrid({ label, rows, chosen, onToggle, disabled = false }: MeterGridProps) {
  const columns = rows[0]?.length ?? 0;
  return (
    <div role="group" aria-label={label} className="w-full max-w-xl rounded-input border border-line bg-surface p-1">
      <div className={cn("grid gap-px", columns === 24 ? "grid-cols-24" : "grid-cols-12")}>
        {rows.flatMap((row, r) => row.map((value, c) => {
          const index = r * columns + c;
          const on = chosen.has(index);
          return (
            <button key={index} type="button" disabled={disabled} aria-pressed={on}
              aria-label={`Row ${r + 1}, column ${c + 1}${value === null ? ", too bright" : ""}`}
              className={cell({ shade: shadeOf(value), chosen: on })}
              onClick={() => onToggle(index)} />
          );
        }))}
      </div>
    </div>
  );
}
