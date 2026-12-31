import { useState } from "react";

import { SaveDialog } from "../patterns/save-dialog";
import { Button } from "../ui/button";
import { Field, TextInput } from "../ui/field";
import { type NameAnswer, nameProblem, nameRefusal } from "./given-name";

const UNNAMED = "Leave it empty and it is called by the Frame it feeds, or by its serial if it feeds none.";

/** Naming a Node (decision 0062), or, with an empty name, taking its name back. */
function NameNodeDialog({ name, given, onSave, onClose }: {
  name: string; given: string | null; onSave: (next: string | null) => Promise<NameAnswer>; onClose: () => void;
}) {
  const [draft, setDraft] = useState(given ?? "");
  const save = async () => {
    const next = draft.trim();
    return (next === "" ? null : nameProblem(next)) ?? nameRefusal(await onSave(next === "" ? null : next));
  };
  return (
    <SaveDialog title={given === null ? `Name ${name}` : `Rename ${name}`} action="Save name" onSave={save} onClose={onClose}>
      {({ busy, edited }) => (
        <Field label="Node name" help={UNNAMED}>
          <TextInput value={draft} disabled={busy} onChange={(text) => { setDraft(text); edited(); }} />
        </Field>
      )}
    </SaveDialog>
  );
}

/** The Node's page's way to its name: the button and the dialog it opens. */
export function NameNode({ name, given, onSave }: {
  name: string; given: string | null; onSave: (next: string | null) => Promise<NameAnswer>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>{given === null ? "Name this Node…" : "Rename…"}</Button>
      {open && <NameNodeDialog name={name} given={given} onSave={onSave} onClose={() => setOpen(false)} />}
    </>
  );
}
