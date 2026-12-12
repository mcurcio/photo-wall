import { useState } from "react";
import type * as React from "react";

import { FindTheCause } from "../domain/find-the-cause";
import type { FrameHeaderView } from "../domain/frame-status";
import { EntityHeader } from "../patterns/entity-header";
import { Note } from "../patterns/fact-row";
import { Button } from "../ui/button";
import { Field, TextInput } from "../ui/field";
import { Link } from "../ui/link";
import { Menu, type MenuItem } from "../ui/menu";
import { Inline } from "../ui/stack";

/** Central's refusal of a Frame name (central/registry.py `rename_frame`), in words. */
const NAME_REFUSALS: Record<string, string> = {
  name_taken: "That name is taken",
  unknown_frame: "This Frame no longer exists",
  unreachable: "Central did not answer. Save again.",
};

/** Central's answer to a rename. */
export type RenameAnswer = { ok: true } | { ok: false; error: string };

/**
 * The Frame's name in its header (#94), renamed in place: Rename opens the name, Save sends it, and
 * a name another Frame has (ignoring case) is refused with "That name is taken". The snapshot
 * carries the saved name everywhere a Frame is listed.
 */
function FrameName({ name, onRename }: { name: string; onRename: (next: string) => Promise<RenameAnswer> }) {
  const [draft, setDraft] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (draft === null) {
    return (
      <Inline label="Frame name">
        <Button variant="ghost" onClick={() => { setDraft(name); setProblem(null); }}>Rename</Button>
      </Inline>
    );
  }
  const save = async () => {
    const next = draft.trim();
    if (next === "" || next.length > 60) {
      setProblem("A name has 1 to 60 characters");
      return;
    }
    setBusy(true);
    const answer = await onRename(next);
    setBusy(false);
    if (answer.ok) setDraft(null);
    else setProblem(NAME_REFUSALS[answer.error] ?? `Central refused it (${answer.error})`);
  };
  return (
    <Inline label="Frame name">
      <Field label="Frame name" error={problem ?? undefined}>
        <TextInput value={draft} onChange={(text) => { setDraft(text); setProblem(null); }} />
      </Field>
      <Button variant="primary" disabled={busy} onClick={() => void save()}>Save name</Button>
      <Button variant="ghost" disabled={busy} onClick={() => setDraft(null)}>Cancel</Button>
    </Inline>
  );
}

export interface FramePageHeaderProps {
  /** The Frame's name (its id when it has none). */
  name: string;
  /** Its status: the chip, since when and where its cause is stated (domain/frame-status.ts `frameHeader`). */
  status: FrameHeaderView;
  /** The Frame's wall, named when the house has more than one. */
  wall: string | null;
  /** The Node and HDMI port that feed it ("Node 3f2a9c, HDMI 1") and that port's place on the Node's page;
   * null: none feeds it yet. */
  fedBy: { name: string; href: string | null } | null;
  back: { text: string; href: string };
  headingRef?: React.Ref<HTMLHeadingElement>;
  onRename: (next: string) => Promise<RenameAnswer>;
  /** The Frame's actions (decision 0036: Skip this Frame, Previous, Pause, Never show, Why); only
   * what Central offers now, each absent otherwise. */
  menu?: { label: string; items: readonly MenuItem[] };
}

/** The Frame page's header: its name (the page's heading), its status with since when and Find the cause, Rename,
 * its wall and what feeds it, and the Frame's everyday actions behind More while Central offers any. */
export function FramePageHeader({ name, status, wall, fedBy, back, headingRef, onRename, menu }: FramePageHeaderProps) {
  return (
    <EntityHeader title={name} level={1} headingRef={headingRef} back={back}
      status={status.chip === null ? null : { ...status.chip, receipt: null }} since={status.since ?? undefined}
      way={status.cause === null ? undefined : <FindTheCause at={status.cause.at} name={name} />}>
      <FrameName key={name} name={name} onRename={onRename} />
      {(wall !== null || fedBy !== null) && (
        <Note>
          {wall !== null && `On the “${wall}” wall`}
          {wall !== null && fedBy !== null && " · "}
          {fedBy !== null && (fedBy.href === null ? `Fed by ${fedBy.name}` : <Link href={fedBy.href}>{`Fed by ${fedBy.name}`}</Link>)}
        </Note>
      )}
      {menu !== undefined && menu.items.length > 0 && <Menu label={menu.label} items={menu.items} />}
    </EntityHeader>
  );
}
