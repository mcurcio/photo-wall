import { useEffect, useState } from "react";

import type { HoldChange, Part, SetupStepView, SetupView } from "../../generated/contract";
import type { Severity } from "../../design/tokens";
import { FactGroup, Note } from "../../patterns/fact-row";
import { OverrideBanner } from "../../patterns/override-banner";
import { ProblemCard } from "../../patterns/problem-card";
import { TaskList } from "../../patterns/task-list";
import { Button } from "../../ui/button";
import { Disclosure } from "../../ui/disclosure";
import { Section } from "../../ui/section";
import { ActionRow, Buttons, Inline, Stack } from "../../ui/stack";
import type { FrameSetupState } from "./use-frame-setup";
import {
  ENDED_NEXT, endedWords, holdWords, nextWords, OFF_WORDS, type OffKind, PART_NAMES, refusalWords, stepWords, UNPROVED,
} from "./words";

export const SETUP_TITLE = "Set up this Frame";
const MARKS: Record<SetupStepView["state"], Severity> = {
  "to-do": "todo", again: "todo", done: "ok", guess: "unknown", stopped: "notice",
};
/** "Just for now" steps the picture the other way from what is off. */
const STEP: Record<OffKind, HoldChange> = {
  "too-bright": { brighter: -1, warmer: 0 }, "too-dim": { brighter: 1, warmer: 0 },
  "too-warm": { brighter: 0, warmer: -1 }, "too-cool": { brighter: 0, warmer: 1 },
};
const STEPS_MAX = 2;
const clamp = (step: number) => Math.max(-STEPS_MAX, Math.min(STEPS_MAX, step));
/** The parts beyond the list's five, for any day. */
const ANY_DAY: readonly { part: Part; label: string; help: string }[] = [
  { part: "changed", label: "I changed the display's settings", help: "Two looks and one match; every light follows." },
  { part: "print", label: "Choose the paper", help: "Matte, canvas or glossy, then a look at your photos." },
  { part: "deeper", label: "Deeper evenings", help: "Turns the display's own light down once, so evening blacks stop glowing." },
  { part: "white", label: "Look at the whites", help: "Whether the display still shows its lightest steps." },
];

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
  view: SetupView; busy: boolean; onCheck: () => void; onHold: (change: HoldChange) => void;
}) {
  const [off, setOff] = useState<OffKind | null>(null);
  const held = { brighter: view.hold?.brighter ?? 0, warmer: view.hold?.warmer ?? 0 };
  const matched = view.steps.some((step) => step.part === "room" && step.state === "done");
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
        <Note>{matched ? "The card says by how much, and the check names the part that is off. Or change it only until the next sunrise or sunset."
          : "This Frame is not matched yet. Set it up below, or change it only until the next sunrise or sunset."}</Note>
        <Buttons>
          {matched && <Button disabled={busy} onClick={onCheck}>Check it against the card</Button>}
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
  view: SetupView | null;
  busy: boolean;
  problem: string | null;
  ended: FrameSetupState["ended"];
  /** When the page read the wall (Central's clock). */
  now: number | null;
  onOpen: (part: Part) => void;
  onCarryOn: () => void;
  onHold: (change: HoldChange) => void;
}

/**
 * "Set up this Frame", on the Frame's Overview (decision 0048): the five parts with where each stands,
 * the next one as its one button, what else can be done any day, and "Looks off right now". No number is
 * typed or shown. There is no Finish: each part is kept as it ends.
 */
export function FrameSetup({ view, busy, problem, ended, now, onOpen, onCarryOn, onHold }: FrameSetupProps) {
  if (view === null) return problem === null ? null : <Section title={SETUP_TITLE}><Note>{refusalWords(problem)}</Note></Section>;
  if (view.display_name === null) {
    return <Section title={SETUP_TITLE}><Note>Photo Wall sees no display on this Frame yet. Once one is on, it is set up from here.</Note></Section>;
  }
  const next = nextWords(view);
  const after = ended === null ? undefined : ENDED_NEXT[ended.how];
  const first = next === "Start with the display";
  const { hold } = view;
  return (
    <Section title={SETUP_TITLE}>
      <Stack>
        {hold !== null && (
          <OverrideBanner kind="setup-hold" label="Just for now" title={holdWords(hold)}
            action={{ label: "Back to as set up", busy, onAction: () => onHold({ brighter: 0, warmer: 0 }) }} />
        )}
        {ended !== null && <Note live>{endedWords(ended.part, ended.how)}</Note>}
        {first && ended === null && (
          <Note>
            By eye, with a sheet of plain white paper: the display first, then tonight&apos;s room, about nine minutes to the
            first good picture. Then each light, whenever you like. Every part is kept as it ends.
          </Note>
        )}
        <TaskList label="Parts" disabled={busy} onOpen={(id) => onOpen(id as Part)}
          tasks={view.steps.map((step) => ({ id: step.part, name: PART_NAMES[step.part], state: stepWords(step, now), severity: MARKS[step.state] }))} />
        {view.room_off && ended === null && <Note>{endedWords("room", "off")}</Note>}
        {view.unproved && ended === null && <Note>{UNPROVED}</Note>}
        <ActionRow>
          {view.sitting !== null ? <Button variant="primary" disabled={busy} onClick={onCarryOn}>{`Carry on: ${PART_NAMES[view.sitting.part]}`}</Button>
            : after !== undefined ? <Button variant="primary" disabled={busy} onClick={() => onOpen(after)}>{PART_NAMES[after]}</Button>
              : next !== null && view.next !== null
                ? <Button variant="primary" disabled={busy} onClick={() => onOpen(view.next as Part)}>{next}</Button> : null}
        </ActionRow>
        {problem !== null && (
          <ProblemCard scope="action" variant="inline" live verdict={{ severity: "notice", label: "Not started", receipt: null }}
            what={refusalWords(problem)} doing={null} />
        )}
        {!first && <LooksOff view={view} busy={busy} onCheck={() => onOpen("check")} onHold={onHold} />}
        {!first && (
          <Disclosure summary="More">
            <Stack>
              {ANY_DAY.map((each) => (
                <Stack key={each.part}>
                  <Inline><Button variant="ghost" disabled={busy} onClick={() => onOpen(each.part)}>{each.label}</Button></Inline>
                  <Note>{each.help}</Note>
                </Stack>
              ))}
            </Stack>
          </Disclosure>
        )}
      </Stack>
    </Section>
  );
}
