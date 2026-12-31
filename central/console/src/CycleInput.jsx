import React from "react";

import { PLAYBACK_LABELS } from "./authoring.js";
import { Field } from "./Field.jsx";

/**
 * The one cycle input (pass 2 slice 3 §4): "Each photo shows for", in seconds
 * (`cycle_seconds`, field `cycle`). The Scene flow asks it on its Playback step.
 *
 * @param {{problems: ReturnType<typeof import("./Field.jsx").useProblems>,
 *          hint?: string, seconds: string|number, onSeconds: (value: string) => void}} props
 */
export function CycleField({ problems, seconds, onSeconds, hint = PLAYBACK_LABELS.cycleHint }) {
  return (
    <Field id={problems.idFor("cycle")} label={PLAYBACK_LABELS.cycle} reason={problems.reasonFor("cycle")}
      hint={hint}>
      {(props) => (
        <span className="field__with-unit">
          <input
            {...props}
            type="number"
            min="1"
            value={seconds}
            onChange={(event) => {
              onSeconds(event.target.value);
              problems.touch("cycle");
            }}
          />
          <span aria-hidden="true">s</span>
        </span>
      )}
    </Field>
  );
}

/**
 * The one loop input (pass 2 slice 3 §4): "Keep repeating" (`loop`, field `loop`).
 * Without `loop`, a Run asks to finish at the end of its first cycle
 * (central/runtime.py `_process`), so a scheduled Scene would play once.
 * The Scene flow keeps it under Playback's Advanced, on by default.
 *
 * @param {{problems: ReturnType<typeof import("./Field.jsx").useProblems>,
 *          loop: boolean, onLoop: (value: boolean) => void}} props
 */
export function LoopField({ problems, loop, onLoop }) {
  const loopId = problems.idFor("loop");
  return (
    <div className="field field--check">
      <label className="field__label" htmlFor={loopId}>
        <input
          id={loopId}
          type="checkbox"
          checked={loop}
          aria-describedby={`${loopId}-hint`}
          onChange={(event) => onLoop(event.target.checked)}
        />
        {PLAYBACK_LABELS.loop}
      </label>
      <p id={`${loopId}-hint`} className="field__hint">
        Its photos play again from the start until its scheduled time ends; when it is not
        scheduled, until you finish it. It stops at the end of the round running when its time
        ends, so it can run over by up to one round.
      </p>
    </div>
  );
}
