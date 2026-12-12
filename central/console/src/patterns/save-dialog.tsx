import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { Button } from "../ui/button";
import { Dialog, DialogClose } from "../ui/dialog";
import { Stack } from "../ui/stack";
import { Note } from "./fact-row";

/**
 * An answer that ends the dialog: only Close remains, so nothing is ever resent. `each` lists a
 * sequence's result per item, as a list named `each.label`. With a `title`, the dialog becomes its
 * outcome: the title says what was done, the form (its warnings) goes, the list comes next, then
 * what is left to do (`ended`), if anything, and focus is on Close.
 */
export type Ended = { each?: { label: string; lines: readonly string[] } }
  & ({ title: string; ended?: string } | { title?: undefined; ended: string });

/**
 * What an add, a change, a remove or a confirm came to. null: taken, the dialog closes. string:
 * refused, it stays open with the words and the confirm may be pressed again. Ended: final words
 * in role=status; the confirm is gone, Cancel reads "Close".
 */
export type Outcome = Promise<string | null | Ended>;

/** A request's answer as the domains' request modules fold it: taken, or refused with a code. */
type Sent = { ok: true } | { ok: false; error: string };

export interface SaveDialogProps {
  title: string;
  /** The confirm button's label: "Save light", "Link", "Confirm remove". */
  action: string;
  /** A remove: the confirm button is the danger one. */
  danger?: boolean;
  /**
   * Check the form and send it: null closes the dialog; words (a problem found before sending, or
   * the refusal) stay in it until the form is edited; an {@link Ended} ends it.
   */
  onSave: () => Outcome;
  onClose: () => void;
  /** The confirm waits until true (Retire's typed handle). Default true. */
  ready?: boolean;
  /** As `DialogProps.finalFocus`: where focus goes when the dialog closes. */
  finalFocus?: () => HTMLElement | null;
  /** The form, given whether a save is on its way (its inputs wait) and `edited`, which clears the words. */
  children: (form: { busy: boolean; edited: () => void }) => ReactNode;
}

/**
 * SaveDialog: the one add, change, remove and confirm flow. The form sits in a Dialog with Cancel
 * and one confirm button; while a save is on its way the dialog is busy (it cannot be dismissed,
 * its buttons wait); a save taken closes it, and one refused keeps it open with the refusal in
 * words beside the form, until the operator edits it or cancels. An answer that ends it (already
 * done, changed since it opened, outcome unknown, a sequence's results) keeps its words in
 * role=status with only Close left, so nothing is ever resent.
 */
export function SaveDialog({
  title, action, danger = false, onSave, onClose, ready = true, finalFocus, children,
}: SaveDialogProps) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [ended, setEnded] = useState<Ended | null>(null);
  const edited = useCallback(() => setProblem(null), []);
  // A dialog that became its outcome (an Ended with a title) puts focus on Close, its one way on.
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const outcome = ended?.title !== undefined;
  useEffect(() => {
    if (outcome) closeRef.current?.focus();
  }, [outcome]);
  const save = async () => {
    setBusy(true);
    const answer = await onSave();
    setBusy(false);
    if (answer === null) {
      onClose();
    } else if (typeof answer === "string") {
      setProblem(answer);
    } else {
      setProblem(null);
      setEnded(answer);
    }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }} busy={busy} title={ended?.title ?? title}
      finalFocus={finalFocus}
      actions={ended === null ? (
        <>
          <DialogClose>Cancel</DialogClose>
          <Button variant={danger ? "danger" : "primary"} disabled={busy || !ready}
            onClick={() => void save()}>{action}</Button>
        </>
      ) : <DialogClose ref={closeRef}>Close</DialogClose>}>
      <Stack>
        {ended?.title === undefined && children({ busy, edited })}
        {problem !== null && <Note live>{problem}</Note>}
        {ended !== null && (ended.title === undefined ? (
          <>
            <Note live>{ended.ended}</Note>
            <EachResult {...ended} />
          </>
        ) : (
          <div role="status" className="flex flex-col gap-3">
            <EachResult {...ended} />
            {ended.ended !== undefined && <p className="m-0">{ended.ended}</p>}
          </div>
        ))}
      </Stack>
    </Dialog>
  );
}

/** A sequence's result for each item. */
function EachResult({ each }: Ended) {
  return each === undefined ? null : (
    <ul aria-label={each.label} className="m-0 list-disc pl-5 text-sm">
      {each.lines.map((line, index) => <li key={index}>{line}</li>)}
    </ul>
  );
}

/** RemoveDialog: SaveDialog's remove, "Remove <name>?", saying what is forgotten. */
export function RemoveDialog({ name, what, onClose, onRemove }: {
  name: string; what: string; onClose: () => void; onRemove: () => Outcome;
}) {
  return (
    <SaveDialog title={`Remove ${name}?`} action="Confirm remove" danger onSave={onRemove} onClose={onClose}>
      {() => <p>{what}</p>}
    </SaveDialog>
  );
}

/**
 * The page's side of the flow: `settle` waits for a request, reads the page again whatever came of
 * it (a refusal may mean the page is out of date), and answers the dialog's Outcome: null with
 * `done` as the page's note when it was taken, else the refusal's words. `say` sets the note
 * directly, for a change made without a dialog.
 */
export function useSaveNote(reread: () => unknown) {
  const [note, say] = useState<string | null>(null);
  const settle = useCallback(async <A extends Sent>(
    request: Promise<A>,
    done: string | ((taken: Extract<A, { ok: true }>) => string),
    refused: (answer: Extract<A, { ok: false }>) => string,
  ): Promise<string | null> => {
    const answer = await request;
    void reread();
    if (!answer.ok) return refused(answer as Extract<A, { ok: false }>);
    say(typeof done === "string" ? done : done(answer as Extract<A, { ok: true }>));
    return null;
  }, [reread]);
  return { note, say, settle };
}
