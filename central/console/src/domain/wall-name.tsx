import { useState } from "react";

import { SaveDialog } from "../patterns/save-dialog";
import { Button } from "../ui/button";
import { Field, TextInput } from "../ui/field";
import { Stack } from "../ui/stack";

/** A wall as Central stores it: its name and its room label (#92). */
export interface Wall { surface_id: string; name: string; room: string }

type Answer = { ok: true } | { ok: false; error: string };

/** Central's refusal of a wall's name (central/registry.py `name_wall`), in words. */
const REFUSALS: Record<string, string> = {
  unknown_wall: "This wall no longer exists.", unreachable: "Central did not answer. Save again.",
};

/** The wall's name and its room label (#92), changed together. The snapshot carries them back. */
function RenameWallDialog({ wall, onSave, onClose }: {
  wall: Wall; onSave: (next: { name: string; room: string }) => Promise<Answer>; onClose: () => void;
}) {
  const [name, setName] = useState(wall.name);
  const [room, setRoom] = useState(wall.room);
  const save = async () => {
    const next = name.trim();
    if (next === "" || next.length > 60) return "A wall's name has 1 to 60 characters.";
    if (room.trim().length > 60) return "A room's label has at most 60 characters.";
    const answer = await onSave({ name: next, room: room.trim() });
    return answer.ok ? null : REFUSALS[answer.error] ?? `Central refused it (${answer.error}).`;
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
  wall: Wall; onSave: (next: { name: string; room: string }) => Promise<Answer>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="ghost" onClick={() => setOpen(true)}>Rename wall</Button>
      {open && <RenameWallDialog wall={wall} onSave={onSave} onClose={() => setOpen(false)} />}
    </>
  );
}
