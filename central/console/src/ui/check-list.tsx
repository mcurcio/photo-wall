export interface CheckListProps {
  /** The group's accessible name. */
  label: string;
  items: readonly { id: string; label: string }[];
  checked: ReadonlySet<string>;
  onChange: (checked: ReadonlySet<string>) => void;
  disabled?: boolean;
}

/**
 * CheckList (design language §4): which of several things, ticked, sent together by the button after it (a
 * setting that acts at once is a Switch). The whole row is the target.
 */
export function CheckList({ label, items, checked, onChange, disabled }: CheckListProps) {
  return (
    <div role="group" aria-label={label} className="flex min-w-0 flex-col">
      {items.map((item) => (
        <label key={item.id} className="flex min-h-11 min-w-0 cursor-pointer items-center gap-3 border-t border-line text-base text-text first:border-t-0 has-disabled:cursor-not-allowed has-disabled:text-muted">
          <input type="checkbox" checked={checked.has(item.id)} disabled={disabled} className="m-0 size-5 shrink-0 cursor-pointer disabled:cursor-not-allowed accent-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            onChange={(event) => {
              const next = new Set(checked);
              if (event.target.checked) next.add(item.id); else next.delete(item.id);
              onChange(next);
            }} />
          <span className="min-w-0 wrap-anywhere">{item.label}</span>
        </label>
      ))}
    </div>
  );
}
