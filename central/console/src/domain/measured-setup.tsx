import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { readDisplaySetup, startRun, stopRun } from "../displaySetupApi";
import type { DisplaySetupView } from "../generated/contract";
import { FactGroup, Note } from "../patterns/fact-row";
import { MeterGrid } from "../patterns/meter-grid";
import { ProblemCard } from "../patterns/problem-card";
import { StepProgress } from "../patterns/step-progress";
import { usePolledRead } from "../polledRead.js";
import { Button } from "../ui/button";
import { Field } from "../ui/field";
import { Slider } from "../ui/slider";
import { Inline, Stack } from "../ui/stack";
import { failureWords, meterRows, runPhase, runProgress } from "./display-setup";
import type { PictureSession } from "./frame-picture";

const RUNNING_MS = 2000;
const IDLE_MS = 10000;

/** The Frame's display setup, read every 2 s while a run goes and every 10 s otherwise, and only while `shown`
 * (the Frame page holds it, so the Picture tab's stories take it as a prop). */
export function useDisplaySetup(frameId: string, shown: boolean): {
  setup: DisplaySetupView | null; refresh: () => Promise<void>;
} {
  const [running, setRunning] = useState(false);
  const load = useCallback(async (previous: DisplaySetupView | null) => {
    const answer = await readDisplaySetup(frameId);
    return answer.ok ? answer.data : previous;
  }, [frameId]);
  const { value, refresh } = usePolledRead(load, {
    cadenceMs: running ? RUNNING_MS : IDLE_MS, skip: !shown, initial: null,
  });
  const setup = value as DisplaySetupView | null;
  const state = setup?.run?.state ?? null;
  useEffect(() => setRunning(state === "running"), [state]);
  return { setup, refresh };
}

/** Placing the meter and the card: the one home of these words. */
const PLACE_HOW = "Stand the meter's camera about two metres from the Frame, facing it, with the whole screen in "
  + "its picture. Put the grey card flat on the wall beside the Frame, in the room's light and out of the screen's "
  + "glow. Then tap the card's cells in the meter's picture below.";
const RUN_HOW = "About fifteen minutes. Photo Wall sets the display's own settings first, then steps each room "
  + "light off and on through the smart home and puts them back afterwards, then corrects only what the display "
  + "left. Keep people and shadows away from the card.";
const NO_METER = "No meter is sending pictures. Set up by eye instead, or turn on the Node with the camera.";
const SHADOWS_HOW = "The display is measured. One judgement is yours: move Gamma until the steps look evenly spaced "
  + "from black to white, the darkest still told apart from black.";
const CHECK_HOW = "Look at the photos for a moment. Press Done to keep all of it, or Revert to put back what was there.";

/**
 * Measure with the meter (decision 0041 §7): place the meter and the grey card, tap the card on the
 * meter's picture, Start; the run's steps as they go, Stop; then the person's two steps, Shadows and
 * Check, in the same live session, so the editor's Done keeps the whole result and Revert puts it
 * back. `setup` is the Frame's display setup as last read; `onChanged` reads it again.
 */
export function MeasuredSetup({ frameId, setup, session, ready, now, onChanged, onLeave }: {
  frameId: string; setup: DisplaySetupView; session: PictureSession; ready: boolean; now: number;
  onChanged: () => void; onLeave: () => void;
}) {
  const phase = runPhase(setup, session.sessionId);
  const [chosen, setChosen] = useState<ReadonlySet<number>>(() => new Set(setup.run?.card_cells ?? []));
  const [problem, setProblem] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const rows = useMemo(() => meterRows(setup), [setup]);
  const adopted = useRef<string | null>(null);
  const run = setup.run;
  const { adoptRun, changeTestPattern } = session;
  // The run's result is this session's: Done keeps it, Revert puts it back.
  useEffect(() => {
    if (phase === "for-you" && run !== null && adopted.current !== run.run_id) {
      adopted.current = run.run_id;
      adoptRun();
    }
  }, [phase, run, adoptRun]);
  useEffect(() => {
    if (phase === "for-you" && ready) changeTestPattern(checking ? null : "grey-ramp");
  }, [phase, ready, checking, changeTestPattern]);

  const start = async () => {
    if (session.sessionId === null) return;
    setProblem(null);
    const answer = await startRun(frameId, { session_id: session.sessionId, card_cells: [...chosen].sort((a, b) => a - b) });
    if (!answer.ok) setProblem(answer.error);
    onChanged();
  };
  const stop = async () => {
    if (run !== null) await stopRun(run.run_id);
    onChanged();
  };
  const toggle = (index: number) => {
    const next = new Set(chosen);
    if (next.has(index)) next.delete(index); else next.add(index);
    setChosen(next);
  };

  if (phase === "running" && run !== null) {
    return (
      <Stack>
        <FactGroup title="Measuring">
          <Stack>
            <StepProgress label="Measuring this display" steps={runProgress(run)} />
            <Inline><Button variant="ghost" onClick={() => { void stop(); }}>Stop</Button></Inline>
          </Stack>
        </FactGroup>
      </Stack>
    );
  }
  if (phase === "for-you" && run !== null) {
    const gamma = session.draft.software.gamma ?? session.view?.software.gamma_tenths ?? 22;
    return (
      <Stack>
        <StepProgress label="Measured" steps={runProgress(run)} />
        <FactGroup title={checking ? "Check and keep" : "Shadows"}>
          <Stack>
            <Note>{checking ? CHECK_HOW : SHADOWS_HOW}</Note>
            {!checking && (
              <Field label="Gamma">
                <Slider min={1.8} max={2.6} step={0.1} unit="" disabled={!ready} value={gamma / 10}
                  format={(shown) => shown.toFixed(1)}
                  onPreview={(next) => session.changeSoftware("gamma", Math.round(next * 10))}
                  onCommit={(next) => session.changeSoftware("gamma", Math.round(next * 10))} />
              </Field>
            )}
          </Stack>
        </FactGroup>
        <Inline>
          {checking ? <Button variant="ghost" onClick={() => setChecking(false)}>Back</Button>
            : <Button onClick={() => setChecking(true)}>Next</Button>}
        </Inline>
      </Stack>
    );
  }
  const present = setup.meter !== null && now - setup.meter.recorded_at < 90;
  const ended = run !== null && (run.state === "failed" || run.state === "stopped") ? run : null;
  return (
    <Stack>
      <FactGroup title="Measure with the meter">
        <Stack>
          {!present ? <Note>{NO_METER}</Note> : (
            <>
              <Note>{PLACE_HOW}</Note>
              <MeterGrid label="What the meter sees" rows={rows} chosen={chosen} onToggle={toggle} disabled={!ready} />
              <Note>{RUN_HOW}</Note>
            </>
          )}
        </Stack>
      </FactGroup>
      {ended !== null && ended.state === "failed" && (
        <ProblemCard scope="central" variant="inline" live verdict={{ severity: "notice", label: "Setup stopped", receipt: null }}
          what={failureWords(ended.failure)} doing={null} />
      )}
      {problem !== null && (
        <ProblemCard scope="central" variant="inline" live verdict={{ severity: "notice", label: "Not started", receipt: null }}
          what="Photo Wall did not start measuring. Try it again." doing={null}
          details={<Note>{`Photo Wall's answer: ${problem}`}</Note>} />
      )}
      <Inline>
        {present && (
          <Button disabled={!ready || chosen.size === 0 || session.sessionId === null} onClick={() => { void start(); }}>
            Start measuring
          </Button>
        )}
        <Button variant="ghost" onClick={onLeave}>Show every setting</Button>
      </Inline>
    </Stack>
  );
}
