import { useEffect, useId, useRef, useState } from "react";

import type { Answer, ButtonView, ChecklistLineView, SettingSaid, SetupLightView, SittingView } from "../../generated/contract";
import { FactGroup, FactRow, Note } from "../../patterns/fact-row";
import { MatchPad } from "../../patterns/match-pad";
import { PlacePicker } from "../../patterns/place-picker";
import { ProblemCard } from "../../patterns/problem-card";
import { ScreenSketch } from "../../patterns/screen-sketch";
import { Button } from "../../ui/button";
import { CheckList } from "../../ui/check-list";
import { Section } from "../../ui/section";
import { SegmentedControl } from "../../ui/segmented-control";
import { ActionRow, Buttons, Stack } from "../../ui/stack";
import { playTone, readyTone } from "./shown-tone";
import { CLOSENESS_WORDS, LIGHT_CHANGES, placeWords, refusalWords, waitingWords } from "./words";

export interface SittingStepProps {
  sitting: SittingView;
  /** The room's lights, for the steps that ask which. */
  lights: readonly SetupLightView[];
  busy: boolean;
  problem: string | null;
  onAnswer: (answer: Answer) => void;
  /** One of the TV's settings, kept as it is said: whether Central has it. */
  onSay: (said: SettingSaid) => Promise<boolean>;
  onStop: () => void;
}

const WAITING = "Waiting for the Frame…";
const LAMPS = "Waiting for the lamps…";
const READY = "Shown on the Frame";
const NO_LAMPS = "No lights are set for this room yet, so no lamp was matched. Add lights under House, Lights.";
const UNSEEN = "The Frame has not shown this yet. Check that the TV is on, or stop and see what the Frame's page says.";
type Said = NonNullable<ChecklistLineView["said"]>;
const SAID: readonly { value: Said; label: string }[] = [
  { value: "done", label: "Done" }, { value: "not-on-tv", label: "Not on my TV" }, { value: "greyed-out", label: "Greyed out" },
];

/** Which of the room's lights reach the Frame: those on now start ticked. */
function LightTicks({ lights, disabled, button, onAnswer }: {
  lights: readonly SetupLightView[]; disabled: boolean; button: ButtonView; onAnswer: (answer: Answer) => void;
}) {
  const [ticked, setTicked] = useState<ReadonlySet<string>>(
    () => new Set(lights.filter((light) => light.reaches ?? light.on).map((light) => light.light)));
  return (
    <Stack>
      {lights.length === 0
        ? <Note>No lights are set for this room yet. The room as it is now still gets its match; add lights under House, Lights.</Note>
        : <CheckList label="Lights that reach this Frame" checked={ticked} onChange={setTicked}
            items={lights.map((light) => ({ id: light.light, label: light.on ? `${light.name} (on now)` : light.name }))} />}
      <Buttons>
        <Button variant="primary" disabled={disabled} onClick={() => onAnswer({ choice: button.choice, lights: [...ticked] })}>
          {button.label}
        </Button>
      </Buttons>
    </Stack>
  );
}

/** The TV's settings, one under another, each with what it should be and what the person found. */
function SettingsList({ lines, disabled, button, onAnswer, onSay }: {
  lines: readonly ChecklistLineView[]; disabled: boolean; button: ButtonView; onAnswer: (answer: Answer) => void;
  onSay: SittingStepProps["onSay"];
}) {
  // Central keeps what is said, from any phone; here stand only the presses it has not answered yet.
  const [pressed, setPressed] = useState<Readonly<Record<string, Said>>>({});
  const said: Readonly<Record<string, Said>> = {
    ...Object.fromEntries(lines.flatMap((line) => line.said === null ? [] : [[line.control, line.said]])), ...pressed,
  };
  const say = async (control: string, value: Said) => {
    setPressed((before) => ({ ...before, [control]: value }));
    if (await onSay({ control, said: value })) {
      setPressed((before) => before[control] === value ? Object.fromEntries(Object.entries(before).filter(([key]) => key !== control)) : before);
    }
  };
  return (
    <Stack>
      {lines.map((line) => (
        <FactGroup key={line.control} title={`${line.name}: ${line.value}`}>
          <Stack>
            <Note>{line.path === null ? line.why : `${line.path}. ${line.why}`}</Note>
            {line.no_picture !== null && <Note>{`No picture can show this. ${line.no_picture}`}</Note>}
            <SegmentedControl<Said | ""> label={`${line.name}, on this TV`} hideLabel value={said[line.control] ?? ""} options={SAID}
              disabled={disabled} onChange={(value) => { if (value !== "") void say(line.control, value); }} />
          </Stack>
        </FactGroup>
      ))}
      <Buttons>
        <Button variant="primary" disabled={disabled} onClick={() => onAnswer({ choice: button.choice, lines: { ...said } })}>{button.label}</Button>
      </Buttons>
    </Stack>
  );
}

/**
 * One step of a Frame's setup by eye, alone on the page: what to do, what the Frame should look like, and the
 * one control that answers it. Every button waits until the Frame shows the step (and the lamps are as asked),
 * and a tone says when, so the eyes stay on the wall. The step, its words and its pictures are Central's.
 */
export function SittingStep({ sitting, lights, busy, problem, onAnswer, onSay, onStop }: SittingStepProps) {
  const waiting = waitingWords(sitting);
  const disabled = busy || !sitting.shown;
  const heading = useId();
  const pressed = useRef(false);
  const { shown, sequence, step } = sitting;
  const { title } = step;
  const place = placeWords(sitting);
  // The Frame has shown the last press: say so by ear.
  useEffect(() => {
    if (shown && pressed.current) {
      pressed.current = false;
      playTone();
    }
  }, [shown, sequence]);
  // A new step reads from its start, and so does a match that began again; else the pad keeps its place under the thumb.
  const again = sitting.can_carry_on ? step.hint : null;
  const told = useRef<string | null>(null);
  useEffect(() => {
    const here = `${step.step} ${title}`;
    const ended = again === null && told.current === here;      // the word is gone: nothing new to read
    told.current = here;
    if (ended) return;
    const start = document.getElementById(heading);
    start?.focus({ preventScroll: true });
    start?.scrollIntoView({ block: "start" });
  }, [step.step, title, heading, again]);
  const answer = (given: Answer) => {
    readyTone();
    pressed.current = true;
    onAnswer(given);
  };
  const press = (choice: string) => answer({ choice });
  const buttons = (
    <Buttons>
      {step.buttons.map((each) => (
        <Button key={each.choice} variant={each.choice === "undo" ? "ghost" : "outline"} disabled={disabled} onClick={() => press(each.choice)}>
          {each.label}
        </Button>
      ))}
    </Buttons>
  );
  const byHand = sitting.waiting.some((light) => light.by_hand);
  const stuck = !byHand && sitting.late && sitting.waiting.length > 0;
  const key = `${step.step}-${sequence}`;
  const controls = {
    choices: () => buttons,
    pad: () => <MatchPad label={title} choices={step.buttons} disabled={disabled} narrowed={sitting.narrowed} onPress={press} />,
    lights: () => <LightTicks key={key} lights={lights} disabled={disabled} button={step.buttons[0]} onAnswer={answer} />,
    lamp: () => lights.length === 0 ? <Note>{NO_LAMPS}</Note> : (
      <Buttons>
        {lights.map((light) => (
          <Button key={light.light} disabled={disabled} onClick={() => answer({ choice: "lamp", lights: [light.light] })}>{light.name}</Button>
        ))}
      </Buttons>
    ),
    place: () => (
      <>
        <PlacePicker label="Where it is" middle="Frame" disabled={disabled} onPick={(direction) => answer({ choice: "place", direction })} />
        {buttons}
      </>
    ),
    checklist: () => <SettingsList key={key} lines={step.checklist} disabled={disabled} button={step.buttons[0]} onAnswer={answer} onSay={onSay} />,
  }[step.control]();
  const ready = sitting.unseen ? UNSEEN : sitting.waiting.length > 0 ? LAMPS : !shown ? WAITING : step.right === null ? null : READY;
  return (
    <Section title={title} heading="name" anchor={heading} action={<Button variant="ghost" onClick={onStop}>Stop for now</Button>}>
      <Stack>
        {place !== null && <Note>{place}</Note>}
        {sitting.closeness !== null && step.control !== "pad" && <Note live>{CLOSENESS_WORDS[sitting.closeness]}</Note>}
        {/* Lamps a person has to switch come first: the step means nothing before. */}
        {byHand ? (
          <>
            <FactRow tone="set">{waiting}</FactRow>
            <Buttons><Button variant="primary" disabled={busy} onClick={() => press("switched")}>Done, go on</Button></Buttons>
          </>
        ) : (
          <>
            <Stack>
              {step.hint !== null && <div role="status"><FactRow tone="set">{step.hint}</FactRow></div>}
              {sitting.can_carry_on && (
                <>
                  <Buttons><Button disabled={busy} onClick={() => press("carry-on")}>{LIGHT_CHANGES.carryOn}</Button></Buttons>
                  <Note>{LIGHT_CHANGES.carryOnMeans}</Note>
                </>
              )}
              {step.say.map((line) => <FactRow key={line} tone="set">{line}</FactRow>)}
            </Stack>
            {step.right !== null && <ScreenSketch label="What the Frame should look like" pictures={[step.right, ...step.wrong]} />}
            {stuck && (
              <FactGroup title={waiting ?? ""}>
                <Buttons>
                  <Button disabled={busy} onClick={() => press("switched")}>I switched it</Button>
                  {sitting.light !== null && sitting.waiting.some((light) => light.light !== sitting.light) && (
                    <Button disabled={busy} onClick={() => press("one-switch")}>They share one switch</Button>
                  )}
                </Buttons>
              </FactGroup>
            )}
            {controls}
            {!stuck && ready !== null && <Note live>{ready}</Note>}
            {(sitting.can_restart || sitting.can_skip) && (
              <ActionRow>
                {sitting.can_restart && <Button variant="ghost" disabled={disabled} onClick={() => press("again")}>Start this match again</Button>}
                {sitting.can_skip && <Button variant="ghost" disabled={busy} onClick={() => press("skip")}>Skip this one</Button>}
              </ActionRow>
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
