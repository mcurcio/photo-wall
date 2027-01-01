import { Radio } from "@base-ui/react/radio";
import { RadioGroup } from "@base-ui/react/radio-group";

import { cn } from "./cn";
import { useFieldControl } from "./field";

export interface SegmentedControlProps<V extends string> {
  /** The choice's visible name and the group's accessible one. */
  label: string;
  /** The label is for a screen reader only: what stands above already says it. */
  hideLabel?: boolean;
  value: V;
  /** Two to five exclusive choices. */
  options: readonly { value: V; label: string }[];
  onChange: (value: V) => void;
  disabled?: boolean;
  /** `grid`: on a phone, the choices two by two filling the width (four longer labels), never a
   * ragged second row. `stack`: on a phone, one choice under another, each the full width (three
   * longer labels, which two by two would leave an empty cell). Default `row`. */
  layout?: "row" | "grid" | "stack";
}

/**
 * SegmentedControl (design language §4): two to five exclusive choices side by side (Base UI
 * RadioGroup: a radio group to a screen reader, arrow keys move the choice). The chosen segment
 * is drawn in the accent, as a selection. A label never breaks: where the choices are wider
 * than the screen (a phone) they wrap onto a second row, each row filling the width, with
 * `layout="grid"` sit two by two, or with `layout="stack"` one under another.
 */
export function SegmentedControl<V extends string>({
  label, hideLabel = false, value, options, onChange, disabled, layout = "row",
}: SegmentedControlProps<V>) {
  // Inside a Field the Field's label names the group (and is the one shown), and its help
  // describes it; alone, the control shows and carries its own label.
  const { labelId, describedBy } = useFieldControl();
  return (
    <div className="flex min-w-0 flex-col gap-1 text-sm text-label">
      {labelId || hideLabel ? null : <span aria-hidden="true">{label}</span>}
      <RadioGroup
        aria-label={labelId ? undefined : label}
        aria-labelledby={labelId}
        aria-describedby={describedBy}
        value={value}
        disabled={disabled}
        onValueChange={(next) => onChange(next as V)}
        className={cn(
          "inline-flex w-fit max-w-full flex-wrap gap-px overflow-hidden rounded-input border border-line-input bg-line-input",
          layout === "grid" && "max-md:grid max-md:w-full max-md:grid-cols-2",
          layout === "stack" && "max-md:w-full max-md:flex-col",
        )}
      >
        {options.map((option) => (
          <Radio.Root
            key={option.value}
            value={option.value}
            className={cn(
              "inline-flex grow cursor-pointer items-center justify-center border-0 bg-surface-input px-3 py-1.5 whitespace-nowrap max-md:min-h-11",
              "font-sans text-sm text-text",
              "focus-visible:relative focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
              "data-checked:bg-accent data-checked:text-on-accent",
              "data-disabled:cursor-not-allowed data-disabled:opacity-60",
            )}
          >
            {option.label}
          </Radio.Root>
        ))}
      </RadioGroup>
    </div>
  );
}
