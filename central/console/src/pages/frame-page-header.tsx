import { useState } from "react";
import type * as React from "react";

import type { WallAsk } from "../domain/everyday-words";
import { type FrameActionEntry, headerActions } from "../domain/frame-actions";
import { FindTheCause } from "../domain/find-the-cause";
import type { FrameHeaderView } from "../domain/frame-status";
import { EntityHeader } from "../patterns/entity-header";
import { Note } from "../patterns/fact-row";
import { Button } from "../ui/button";
import { Field, TextInput } from "../ui/field";
import { Link } from "../ui/link";
import { Menu } from "../ui/menu";
import { Buttons, Inline } from "../ui/stack";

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
  /** What may be pressed on the Frame (domain/frame-actions.ts `frameActions`, Home's list), and the press. */
  actions?: { frameId: string; entries: readonly FrameActionEntry[]; onAsk: (action: WallAsk) => void };
  /** The request in progress on the Frame, under the actions (an `AckBadge`, or an inline `ProblemCard`). */
  ask?: React.ReactNode;
  /** While the Frame is paused: "Paused until 22:04", in its line beside what feeds it. */
  paused?: string | null;
}

/** The header's actions: Skip and Pause (or Carry on) as buttons, the rest in More ("More actions for Hall"). */
function FrameActions({ name, frameId, entries, onAsk }: { name: string } & NonNullable<FramePageHeaderProps["actions"]>) {
  const { buttons, menu } = headerActions(entries, frameId);
  return (
    <Buttons>
      {buttons.map((entry) => entry.kind === "action" && (
        <Button key={entry.action} variant={entry.action === "skip" ? "primary" : undefined} disabled={entry.busy === true}
          onClick={() => onAsk(entry.action)}>
          {entry.label}
        </Button>
      ))}
      {menu.length > 0 && (
        <Menu label={`More actions for ${name}`} items={menu.map((entry) => (entry.kind === "link"
          ? { label: entry.label, href: entry.href } : { label: entry.label, onAction: () => onAsk(entry.action) }))} />
      )}
    </Buttons>
  );
}

/** The Frame page's header: its name (the page's heading), its status with since when and Find the cause, Rename,
 * its wall, what feeds it and whether it is paused, and the everyday actions Central accepts of it now: the
 * same list as its tile's menu on Home (decision 0036, slice 3), never a Node's action. */
export function FramePageHeader({ name, status, wall, fedBy, back, headingRef, onRename, actions, ask, paused = null }: FramePageHeaderProps) {
  const line = [wall !== null, fedBy !== null, paused !== null].some(Boolean);
  return (
    <EntityHeader title={name} level={1} headingRef={headingRef} back={back}
      status={status.chip === null ? null : { ...status.chip, receipt: null }} since={status.since ?? undefined}
      way={status.cause === null ? undefined : <FindTheCause at={status.cause.at} name={name} />}
      actions={actions === undefined ? undefined : (
        <>
          <FrameActions name={name} frameId={actions.frameId} entries={actions.entries} onAsk={actions.onAsk} />
          {ask}
        </>
      )}>
      <FrameName key={name} name={name} onRename={onRename} />
      {line && (
        <Note>
          {[
            wall !== null && `On the “${wall}” wall`,
            fedBy !== null && (fedBy.href === null ? `Fed by ${fedBy.name}` : <Link key="fed" href={fedBy.href}>{`Fed by ${fedBy.name}`}</Link>),
            paused,
          ].filter((part) => part !== false && part !== null).flatMap((part, index) => (index === 0 ? [part] : [" · ", part]))}
        </Note>
      )}
    </EntityHeader>
  );
}
