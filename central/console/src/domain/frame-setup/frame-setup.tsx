import { useEffect, useState } from "react";

import type { HoldChange, SetupView, ToolId } from "../../generated/contract";
import { FactGroup, Note } from "../../patterns/fact-row";
import { OverrideBanner } from "../../patterns/override-banner";
import { ProblemCard } from "../../patterns/problem-card";
import { TaskList } from "../../patterns/task-list";
import { Button } from "../../ui/button";
import { Disclosure } from "../../ui/disclosure";
import { Field } from "../../ui/field";
import { Section } from "../../ui/section";
import { SegmentedControl } from "../../ui/segmented-control";
import { ActionRow, Buttons, Stack } from "../../ui/stack";
import type { FrameSetupState } from "./use-frame-setup";
import {
  closedWords, GROUPS, holdWords, isNew, LIGHT_CHANGES, nextWords, OFF_WORDS, type OffKind, refusalWords, ROOM_OFF, STANDING_MARKS,
  toolLacks, toolName, toolWords, UNPROVED,
} from "./words";

/** "Set up Fireplace": the Frame by its name. */
export const setupTitle = (name: string) => `Set up ${name}`;
/** "Just for now" steps the picture the other way from what is off. */
const STEP: Record<OffKind, HoldChange> = {
  "too-bright": { brighter: -1, warmer: 0 }, "too-dim": { brighter: 1, warmer: 0 },
  "too-warm": { brighter: 0, warmer: -1 }, "too-cool": { brighter: 0, warmer: 1 },
};
const STEPS_MAX = 2;
const clamp = (step: number) => Math.max(-STEPS_MAX, Math.min(STEPS_MAX, step));
/** While a match goes on, the page is dark whatever the phone's scheme, so it adds no light to the room. */
export function useDarkPage(on: boolean): void {
  useEffect(() => {
    if (!on) return undefined;
    const root = document.documentElement;
    const before = root.dataset.scheme;
    root.dataset.scheme = "dark";
    return () => {
      if (before === undefined) delete root.dataset.scheme;
      else root.dataset.scheme = before;
    };
  }, [on]);
}

/** Looks off right now: what is off, then the card or "Just for now". No answer here raises a setting. */
function LooksOff({ view, busy, onCheck, onHold }: {
  view: SetupView; busy: boolean; onCheck: (tool: ToolId) => void; onHold: (change: HoldChange) => void;
}) {
  const [off, setOff] = useState<OffKind | null>(null);
  const held = { brighter: view.hold?.brighter ?? 0, warmer: view.hold?.warmer ?? 0 };
  const matched = view.tools.some((tool) => tool.tool === "room" && tool.at !== null);
  // By day the card is matched as a daylight sample, after dark as tonight's room.
  const card = (["room", "daylight"] as const).find((tool) => toolLacks(view, tool) === null);
  if (off === null) {
    return (
      <Disclosure summary="Looks off right now">
        <Stack>
          <Note>What is off?</Note>
          <Buttons>
            {(Object.keys(OFF_WORDS) as OffKind[]).map((kind) => (
              <Button key={kind} disabled={busy} onClick={() => setOff(kind)}>{OFF_WORDS[kind]}</Button>
            ))}
          </Buttons>
        </Stack>
      </Disclosure>
    );
  }
  const step = STEP[off];
  return (
    <FactGroup title={`${OFF_WORDS[off]} right now`}>
      <Stack>
        <Note>{matched ? "The card says by how much: match it once more. Or change it only until the next sunrise or sunset."
          : "This Frame is not matched yet. Set it up below, or change it only until the next sunrise or sunset."}</Note>
        <Buttons>
          {matched && card !== undefined && <Button disabled={busy} onClick={() => onCheck(card)}>Check it against the card</Button>}
          <Button disabled={busy} onClick={() => {
            onHold({ brighter: clamp(held.brighter + step.brighter), warmer: clamp(held.warmer + step.warmer) });
            setOff(null);
          }}>Just for now</Button>
          <Button variant="ghost" onClick={() => setOff(null)}>Cancel</Button>
        </Buttons>
      </Stack>
    </FactGroup>
  );
}

export interface FrameSetupProps {
  /** The Frame's name. */
  name: string;
  view: SetupView | null;
  busy: boolean;
  problem: string | null;
  ended: FrameSetupState["ended"];
  /** When the page read the wall (Central's clock). */
  now: number | null;
  onOpen: (tool: ToolId) => void;
  onCarryOn: () => void;
  onHold: (change: HoldChange) => void;
  onLightChange: (choice: SetupView["light_changes"]) => void;
}

/** What a light that changes does to a match: chosen once in a long while, so its line says what it is and opens to
 * the choice (as the week page's hold). */
function LightChanges({ value, busy, onChange }: {
  value: SetupView["light_changes"]; busy: boolean; onChange: FrameSetupProps["onLightChange"];
}) {
  const { label, ways, help } = LIGHT_CHANGES;
  return (
    <Disclosure summary={`${label}: ${ways[value].toLowerCase()}`}>
      <Field label={label} help={help}>
        <SegmentedControl label={label} value={value} disabled={busy} onChange={onChange}
          options={[{ value: "start-again", label: ways["start-again"] }, { value: "carry-on", label: ways["carry-on"] }]} />
      </Field>
    </Disclosure>
  );
}

/**
 * Setting a Frame up, on its Overview (decisions 0048, 0066): a toolbox. Every tool with how it stands, the TV's
 * first, each opened at any time; one button follows the first evening through them; and "Looks off right
 * now". No number is typed or shown. There is no Finish: each tool's result is kept as it ends.
 */
export function FrameSetup({ name, view, busy, problem, ended, now, onOpen, onCarryOn, onHold, onLightChange }: FrameSetupProps) {
  const title = setupTitle(name);
  if (view === null) return problem === null ? null : <Section title={title}><Note>{refusalWords(problem)}</Note></Section>;
  if (view.display_name === null) {
    return <Section title={title}><Note>Hearth sees no TV on this Frame yet. Once one is on, it is set up from here.</Note></Section>;
  }
  const next = nextWords(view);
  const after = ended?.next ?? undefined;
  const first = isNew(view);
  const { hold } = view;
  const closed = ended === null && view.sitting === null ? closedWords(view, now) : null;
  return (
    <Section title={title}>
      <Stack>
        {hold !== null && (
          <OverrideBanner kind="setup-hold" label="Just for now" title={holdWords(hold)}
            action={{ label: "Back to as set up", busy, onAction: () => onHold({ brighter: 0, warmer: 0 }) }} />
        )}
        {ended !== null && <Note live>{ended.words}</Note>}
        {closed !== null && <Note live>{closed}</Note>}
        {first && ended === null && (
          <Note>
            By eye, with the TV&apos;s remote and a sheet of plain white paper. The first evening goes through the TV, then the
            picture. Or open any tool below, in any order: each is kept as it ends.
          </Note>
        )}
        {view.sitting === null && after === undefined && next !== null && next.waits !== null && <Note>{next.waits}</Note>}
        <ActionRow>
          {view.sitting !== null ? <Button variant="primary" disabled={busy} onClick={onCarryOn}>{`Carry on: ${toolName(view, view.sitting.tool)}`}</Button>
            : after !== undefined ? <Button variant="primary" disabled={busy} onClick={() => onOpen(after)}>{toolName(view, after)}</Button>
              : next !== null && next.waits === null
                ? <Button variant="primary" disabled={busy} onClick={() => onOpen(next.tool)}>{next.label}</Button> : null}
        </ActionRow>
        {problem !== null && (
          <ProblemCard scope="action" variant="inline" live verdict={{ severity: "notice", label: "Not started", receipt: null }}
            what={refusalWords(problem)} doing={null} />
        )}
        {view.room_off && ended === null && <Note>{ROOM_OFF}</Note>}
        {view.unproved && ended === null && <Note>{UNPROVED}</Note>}
        {GROUPS.map(({ group, title: heading }) => (
          <FactGroup key={group} title={heading}>
            <TaskList label={heading} disabled={busy} onOpen={(id) => onOpen(id as ToolId)}
              tasks={view.tools.filter((tool) => tool.group === group).map((tool) => ({
                id: tool.tool, name: tool.name, state: toolWords(tool, now), disabled: tool.lacks !== null,
                severity: group === "check" && tool.state === "to-do" ? null : STANDING_MARKS[tool.state],
              }))} />
          </FactGroup>
        ))}
        {!first && <LooksOff view={view} busy={busy} onCheck={onOpen} onHold={onHold} />}
        {(!first || view.light_changes === "carry-on") && <LightChanges value={view.light_changes} busy={busy} onChange={onLightChange} />}
      </Stack>
    </Section>
  );
}
