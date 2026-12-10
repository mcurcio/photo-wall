import { Dialog as BaseDialog } from "@base-ui/react/dialog";
import * as React from "react";

import { Button, type ButtonProps } from "./button";
import { cn } from "./cn";

const BusyContext = React.createContext(false);

const UnderOverlayContext = React.createContext(false);

/**
 * A modal above every dialog is open: the shell's sign-in screen (SignInScreen.jsx), one native
 * `<dialog>` in the top layer. A modal Base UI dialog hides every element outside it from
 * assistive tech (`aria-hidden`) and traps focus, so the sign-in screen opened over it would be
 * out of the accessibility tree. While `active`, every {@link Dialog} and Sheet below stops being
 * modal (`modal={false}`: nothing hidden, no trap; the native dialog makes them inert itself) and
 * cannot be dismissed, so each keeps what was typed and is modal again once it ends.
 */
export function UnderOverlay({ active, children }: { active: boolean; children: React.ReactNode }) {
  return <UnderOverlayContext.Provider value={active}>{children}</UnderOverlayContext.Provider>;
}

/**
 * The props a Base UI Dialog.Root takes under {@link UnderOverlay}: its modality, and its
 * `onOpenChange` that refuses a close while the overlay is up or `held` (a request in flight).
 */
export function useOverlaidRoot(
  onOpenChange: (open: boolean) => void,
  held = false,
): Pick<React.ComponentProps<typeof BaseDialog.Root>, "modal" | "disablePointerDismissal" | "onOpenChange"> {
  const under = React.useContext(UnderOverlayContext);
  const keep = under || held;
  const keepRef = React.useRef(keep);
  keepRef.current = keep;
  return {
    modal: !under,
    disablePointerDismissal: keep,
    onOpenChange: (next, details) => {
      if (!next && keepRef.current) {
        details.cancel();
        return;
      }
      onOpenChange(next);
    },
  };
}

export interface DialogProps {
  open: boolean;
  /** Called with `false` on Escape, an outside press or a {@link DialogClose}; never while busy. */
  onOpenChange: (open: boolean) => void;
  /**
   * A request is in flight: Escape, an outside press and every {@link DialogClose} do
   * nothing, and focus moves to the dialog itself (its buttons are disabled then, so it
   * does not fall out of the dialog). The rule of ConfirmAction.jsx.
   */
  busy?: boolean;
  title: React.ReactNode;
  children: React.ReactNode;
  /** The action row: the confirm button and a {@link DialogClose}. */
  actions?: React.ReactNode;
  /**
   * Where focus goes when the dialog closes (Base UI Popup `finalFocus`); default: what opened it.
   * Called at close, once the render that closed it has committed, so it can name what the close's
   * own write rendered; null falls back to what opened it.
   */
  finalFocus?: () => HTMLElement | null;
}

/**
 * Dialog: a modal over the page (but under the sign-in screen: {@link UnderOverlay}), titled, with
 * an action row. The popup never grows past the viewport (five sixths of it, as the Sheet's; the
 * lint refuses an arbitrary `calc` value): a tall body scrolls inside it, so its action row stays
 * reachable on a phone.
 */
export function Dialog({ open, onOpenChange, busy = false, title, children, actions, finalFocus }: DialogProps) {
  const popupRef = React.useRef<HTMLDivElement | null>(null);
  const root = useOverlaidRoot(onOpenChange, busy);

  // What had focus when it opened: where a `finalFocus` that names nothing sends focus back.
  const openerRef = React.useRef<Element | null>(null);
  if (open && openerRef.current === null && typeof document !== "undefined") {
    openerRef.current = document.activeElement;
  }

  React.useEffect(() => {
    if (busy) {
      popupRef.current?.focus();
    }
  }, [busy]);

  // Base UI resolves its return target while the popup unmounts, before the render that closed it
  // has attached its refs, and moves focus to that target's first tabbable child. A named
  // successor is resolved once that render has committed, and focused itself (a radiogroup's
  // container, not its first radio).
  const returnFocus = finalFocus === undefined ? undefined : () => {
    queueMicrotask(() => {
      const opener = openerRef.current;
      const target = finalFocus() ?? (opener instanceof HTMLElement ? opener : null);
      if (target?.isConnected) target.focus({ preventScroll: true });
    });
    return false;
  };

  return (
    <BaseDialog.Root open={open} {...root}>
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className="fixed inset-0 bg-surface/70" />
        <BaseDialog.Popup
          ref={popupRef}
          tabIndex={-1}
          aria-busy={busy}
          finalFocus={returnFocus}
          className={cn(
            "fixed inset-x-4 top-1/2 mx-auto max-h-5/6 max-w-120 -translate-y-1/2 overflow-y-auto",
            "rounded-card border border-line bg-surface-raised p-6 font-sans text-text shadow-lg shadow-shadow",
            "focus-visible:outline-2 focus-visible:outline-focus",
        )}
        >
          <BaseDialog.Title className="m-0 mb-3 text-lg font-semibold">{title}</BaseDialog.Title>
          <div className="text-sm">{children}</div>
          {actions !== undefined && (
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <BusyContext.Provider value={busy}>{actions}</BusyContext.Provider>
            </div>
          )}
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}

/** The dialog's Cancel or Close: disabled while the dialog is busy. */
export function DialogClose({ children, disabled, ...props }: ButtonProps) {
  const busy = React.useContext(BusyContext);
  return (
    <BaseDialog.Close render={<Button {...props} disabled={busy || disabled} />}>
      {children}
    </BaseDialog.Close>
  );
}
