import { useEffect, useId, useRef, useState } from "react";

import type { Answer, Ask, SetupLightView, SittingView } from "../../generated/contract";
import { FactGroup, FactRow, Note } from "../../patterns/fact-row";
import { MatchPad } from "../../patterns/match-pad";
import { PlacePicker } from "../../patterns/place-picker";
import { ProblemCard } from "../../patterns/problem-card";
import { SquarePicker } from "../../patterns/square-picker";
import { Button } from "../../ui/button";
import { Field } from "../../ui/field";
import { Section } from "../../ui/section";
import { Buttons, Inline, Stack } from "../../ui/stack";
import { Switch } from "../../ui/switch";
import { playTone, readyTone } from "./shown-tone";
import { askWords, type Choice, CLOSENESS_WORDS, refusalWords, waitingWords } from "./words";

export interface SittingStepProps {
  sitting: SittingView;
  /** The display's name, for its own names of its controls. */
  display: string | null;
  /** The room's lights, for the step that asks which reach this Frame. */
  lights: readonly SetupLightView[];
  busy: boolean;
  problem: string | null;
  onAnswer: (answer: Answer) => void;
  onStop: () => void;
}

const WAITING = "Waiting for the Frame…";
const LAMPS = "Waiting for the lamps…";
const READY = "Shown on the Frame";
const UNSEEN = "The Frame has not shown this yet. Check that the display is on, or stop and see what the Frame's page says.";

/** The steps a match can be started over from. */
const AGAIN: ReadonlySet<Ask> = new Set<Ask>(["pad", "square", "colour", "compare"]);

/** Which of the room's lights reach the Frame: those on now start ticked. */
function LightTicks({ lights, disabled, choice, onAnswer }: {
  lights: readonly SetupLightView[]; disabled: boolean; choice: Choice; onAnswer: (answer: Answer) => void;
}) {
  const [ticked, setTicked] = useState<ReadonlySet<string>>(
    () => new Set(lights.filter((light) => light.reaches ?? light.on).map((light) => light.light)));
  if (lights.length === 0) {
    return (
      <Stack>
        <Note>No lights are set for this room yet. The room as it is now still gets its match; add lights under House, Lights.</Note>
        <Buttons><Button disabled={disabled} onClick={() => onAnswer({ choice: choice.choice, lights: [] })}>{choice.label}</Button></Buttons>
      </Stack>
    );
  }
  return (
    <Stack>
      {lights.map((light) => (
        <Field key={light.light} label={light.on ? `${light.name} (on now)` : light.name}>
          <Switch checked={ticked.has(light.light)} onChange={(on) => {
            const next = new Set(ticked);
            if (on) next.add(light.light); else next.delete(light.light);
            setTicked(next);
          }} />
        </Field>
      ))}
      <Buttons>
        <Button variant="primary" disabled={disabled} onClick={() => onAnswer({ choice: choice.choice, lights: [...ticked] })}>
          {choice.label}
        </Button>
      </Buttons>
    </Stack>
  );
}

/**
 * One step of a Frame's setup by eye, alone on the page: what to do, and the one control that answers it.
 * Every button waits until the Frame shows the step (and the lamps are as asked), and a tone says when,
 * so the eyes stay on the wall. Which step comes next is Central's; every word is words.ts's.
 */
export function SittingStep({ sitting, display, lights, busy, problem, onAnswer, onStop }: SittingStepProps) {
  const words = askWords(sitting, display);
  const waiting = waitingWords(sitting);
  const disabled = busy || !sitting.shown;
  const heading = useId();
  const pressed = useRef(false);
  const { shown, sequence, ask } = sitting;
  // The Frame has shown the last press: say so by ear.
  useEffect(() => {
    if (shown && pressed.current) {
      pressed.current = false;
      playTone();
    }
  }, [shown, sequence]);
  // A new step reads from its start; the pad keeps its place under the thumb.
  useEffect(() => { document.getElementById(heading)?.focus({ preventScroll: true }); }, [ask, heading]);
  const answer = (given: Answer) => {
    readyTone();
    pressed.current = true;
    onAnswer(given);
  };
  const press = (choice: string) => answer({ choice });
  const buttons = (choices: readonly Choice[]) => (
    <Buttons>
      {choices.map((each) => (
        <Button key={each.choice} variant={each.choice === "undo" ? "ghost" : "outline"} disabled={disabled} onClick={() => press(each.choice)}>
          {each.label}
        </Button>
      ))}
    </Buttons>
  );
  const byHand = sitting.waiting.some((light) => light.by_hand);
  const stuck = !byHand && sitting.late && sitting.waiting.length > 0;
  const controls = words.kind === "pad" ? (
    <MatchPad label={words.title} choices={words.choices} disabled={disabled} narrowed={sitting.narrowed} onPress={press} />
  ) : words.kind === "squares" ? (
    <>
      <SquarePicker label="Squares on the Frame" squares={sitting.codes} disabled={disabled}
        onPick={(square) => answer({ choice: "square", square })} />
      {buttons(words.choices)}
    </>
  ) : words.kind === "lights" ? (
    <LightTicks lights={lights} disabled={disabled} choice={words.choices[0]} onAnswer={answer} />
  ) : words.kind === "place" ? (
    <>
      <PlacePicker label="Where it is" middle="Frame" disabled={disabled} onPick={(direction) => answer({ choice: "place", direction })} />
      {buttons(words.choices)}
    </>
  ) : buttons(words.choices);
  return (
    <Section title={words.title} heading="name" anchor={heading} beside={<Button variant="ghost" onClick={onStop}>Stop for now</Button>}>
      <Stack>
        {sitting.closeness !== null && sitting.ask !== "pad" && <Note live>{CLOSENESS_WORDS[sitting.closeness]}</Note>}
        {/* Lamps a person has to switch come first: the step means nothing before. */}
        {byHand ? (
          <>
            <FactRow tone="set">{waiting}</FactRow>
            <Buttons><Button variant="primary" disabled={busy} onClick={() => press("switched")}>Done, go on</Button></Buttons>
          </>
        ) : (
          <>
            <div>{words.say.map((line) => <FactRow key={line} tone="set">{line}</FactRow>)}</div>
            {stuck && (
              <FactGroup title={waiting ?? ""}>
                <Buttons>
                  <Button disabled={busy} onClick={() => press("switched")}>I switched it</Button>
                  {sitting.kind === "light" && sitting.waiting.some((light) => light.light !== sitting.light) && (
                    <Button disabled={busy} onClick={() => press("one-switch")}>They share one switch</Button>
                  )}
                  {sitting.part === "lights" && sitting.kind !== "room" && (
                    <Button disabled={busy} onClick={() => press("skip")}>Skip this light</Button>
                  )}
                </Buttons>
              </FactGroup>
            )}
            {controls}
            {!stuck && <Note live>{sitting.unseen ? UNSEEN : shown ? READY : sitting.waiting.length > 0 ? LAMPS : WAITING}</Note>}
            {AGAIN.has(ask) && (
              <Inline><Button variant="ghost" disabled={disabled} onClick={() => press("again")}>Start this match again</Button></Inline>
            )}
          </>
        )}
        {problem !== null && (
          <ProblemCard scope="action" variant="inline" live verdict={{ severity: "notice", label: "Not taken", receipt: null }}
            what={refusalWords(problem)} doing={null} />
        )}
      </Stack>
    </Section>
  );
}
