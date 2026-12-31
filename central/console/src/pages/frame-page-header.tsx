import { useState } from "react";
import type * as React from "react";

import type { WallAsk } from "../domain/everyday-words";
import { type FrameActionEntry, headerActions } from "../domain/frame-actions";
import { FindTheCause } from "../domain/find-the-cause";
import type { FrameHeaderView } from "../domain/frame-status";
import { PresentedPicture, type PresentedPictureProps, presentedState } from "../domain/presented-picture";
import { EntityHeader } from "../patterns/entity-header";
import { Note } from "../patterns/fact-row";
import { SaveDialog } from "../patterns/save-dialog";
import { Button } from "../ui/button";
import { Field, TextInput } from "../ui/field";
import { Link } from "../ui/link";
import { Menu, type MenuItem } from "../ui/menu";
import { ActionRow } from "../ui/stack";

/** Central's refusal of a Frame name (central/registry.py `rename_frame`), in words. */
const NAME_REFUSALS: Record<string, string> = {
  name_taken: "That name is taken",
  unknown_frame: "This Frame no longer exists",
  unreachable: "Central did not answer. Save again.",
};

/** Central's answer to a rename. */
export type RenameAnswer = { ok: true } | { ok: false; error: string };

/**
 * Renaming the Frame (#94), from its header's More menu: Save sends the name, and a name another Frame has
 * (ignoring case) is refused with "That name is taken". The snapshot carries the saved name everywhere a
 * Frame is listed.
 */
function RenameDialog({ name, onRename, onClose, from }: {
  name: string; onRename: (next: string) => Promise<RenameAnswer>; onClose: () => void; from: HTMLElement | null;
}) {
  const [draft, setDraft] = useState(name);
  const save = async () => {
    const next = draft.trim();
    if (next === "" || next.length > 60) return "A name has 1 to 60 characters";
    const answer = await onRename(next);
    return answer.ok ? null : NAME_REFUSALS[answer.error] ?? `Central refused it (${answer.error})`;
  };
  return (
    <SaveDialog title={`Rename ${name}`} action="Save name" onSave={save} onClose={onClose} finalFocus={() => from}>
      {({ busy, edited }) => (
        <Field label="Frame name">
          <TextInput value={draft} disabled={busy} onChange={(text) => { setDraft(text); edited(); }} />
        </Field>
      )}
    </SaveDialog>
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
  /** What the Frame presents now (setting #106, shown and never set), from Home's read: its picture beside the name
   * with "Presented since 21:04"; none before Home is read, and none for a Frame in setup. */
  presented?: Omit<PresentedPictureProps, "name" | "place">;
}

/** The header's actions in one row: Skip and Pause (or Carry on) as buttons, the rest and Rename in More ("More
 * actions for Hall"). */
function FrameActions({ name, actions, onRename }: Pick<FramePageHeaderProps, "name" | "actions" | "onRename">) {
  const [renaming, setRenaming] = useState<{ from: HTMLElement | null } | null>(null);
  const { buttons, menu } = actions === undefined ? { buttons: [], menu: [] } : headerActions(actions.entries, actions.frameId);
  const items: MenuItem[] = [
    ...menu.map((entry): MenuItem => (entry.kind === "link"
      ? { label: entry.label, href: entry.href } : { label: entry.label, onAction: () => actions?.onAsk(entry.action) })),
    { label: "Rename", onAction: (from) => setRenaming({ from: from?.currentTarget ?? null }) },
  ];
  return (
    <>
      <ActionRow more={<Menu label={`More actions for ${name}`} items={items} face="dots" />}>
        {buttons.map((entry) => entry.kind === "action" && (
          <Button key={entry.action} variant={entry.action === "skip" ? "primary" : undefined} disabled={entry.busy === true}
            onClick={() => actions?.onAsk(entry.action)}>
            {entry.label}
          </Button>
        ))}
      </ActionRow>
      {renaming !== null && (
        <RenameDialog name={name} onRename={onRename} from={renaming.from} onClose={() => setRenaming(null)} />
      )}
    </>
  );
}

/** The Frame page's header: its name (the page's heading), its status with since when and Find the cause,
 * its wall, what feeds it and whether it is paused, what it presents now (#106), and the everyday actions Central
 * accepts of it now: the same list as its tile's menu on Home (decision 0036, slice 3), with Rename, never a Node's action. */
export function FramePageHeader({
  name, status, wall, fedBy, back, headingRef, onRename, actions, ask, paused = null, presented,
}: FramePageHeaderProps) {
  const line = [wall !== null, fedBy !== null, paused !== null].some(Boolean);
  return (
    <EntityHeader title={name} level={1} headingRef={headingRef} back={back}
      picture={presented === undefined || presentedState(presented.status, presented.presenting) === "setup" ? undefined : (
        <PresentedPicture name={name} place="header" status={presented.status} presenting={presented.presenting}
          stale={presented.stale} now={presented.now} shape={presented.shape} thumbnail={presented.thumbnail} />
      )}
      status={status.chip === null ? null : { ...status.chip, receipt: null }} since={status.since ?? undefined}
      way={status.cause === null ? undefined : <FindTheCause at={status.cause.at} name={name} />}
      actions={(
        <>
          <FrameActions name={name} actions={actions} onRename={onRename} />
          {actions !== undefined && ask}
        </>
      )}>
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
