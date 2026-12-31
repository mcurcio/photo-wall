import { useState } from "react";

import { SaveDialog } from "../patterns/save-dialog";
import { Button } from "../ui/button";
import { Field, TextInput } from "../ui/field";
import { Stack } from "../ui/stack";
import { type NameAnswer, nameProblem, nameRefusal, roomProblem } from "./given-name";

/** A wall as Central stores it: its name and its room label (#92). */
export interface Wall { surface_id: string; name: string; room: string }

/** The wall's name and its room label (#92), changed together. The snapshot carries them back. */
function RenameWallDialog({ wall, onSave, onClose }: {
  wall: Wall; onSave: (next: { name: string; room: string }) => Promise<NameAnswer>; onClose: () => void;
}) {
  const [name, setName] = useState(wall.name);
  const [room, setRoom] = useState(wall.room);
  const save = async () => {
    return nameProblem(name) ?? roomProblem(room) ?? nameRefusal(await onSave({ name: name.trim(), room: room.trim() }));
  };
  return (
    <SaveDialog title={`Rename ${wall.name}`} action="Save wall name" onSave={save} onClose={onClose}>
      {({ busy, edited }) => (
        <Stack>
          <Field label="Wall name">
            <TextInput value={name} disabled={busy} onChange={(text) => { setName(text); edited(); }} />
          </Field>
          <Field label="Room">
            <TextInput value={room} disabled={busy} onChange={(text) => { setRoom(text); edited(); }} />
          </Field>
        </Stack>
      )}
    </SaveDialog>
  );
}

/** Rename wall: the button and the dialog it opens. */
export function RenameWall({ wall, onSave }: {
  wall: Wall; onSave: (next: { name: string; room: string }) => Promise<NameAnswer>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="ghost" onClick={() => setOpen(true)}>Rename wall</Button>
      {open && <RenameWallDialog wall={wall} onSave={onSave} onClose={() => setOpen(false)} />}
    </>
  );
}
