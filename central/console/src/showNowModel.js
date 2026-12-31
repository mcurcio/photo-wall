/**
 * The Show-now flow's shape (flow design §7 J7): its steps, which step asks each field,
 * its one instance and its route, its seed, and the draft rules for the activation
 * key. Pure: no React; tests/test_console_show_now.py drives it under Node.
 *
 * THE DRAFT is `{sceneId, priority, repeat, activationKey, frames, target, howLong}`.
 * `priority` is null while it follows its default (showState.js `coveringPriority` of the
 * chosen Frames, read from the current snapshot), or the operator's own value once changed
 * under Advanced. `repeat` is "ignore" ("Leave it running", the default) or "restart".
 * `frames` is null while it follows the starting choice (setting #85: every Frame of the
 * Scene, each ticked explicitly; or, from "Show now here…", `target` alone when the Scene
 * reaches it), else the Frames the person ticked ({@link chosenFrames}). `howLong` is how the
 * Show now ends (central/show_now.py `ShowNowEnd`): "after" the remembered length (#84),
 * "night-off" (the chosen Frames' next Night off) or "until-stopped" (decision 0036, As
 * built: slice 3; UX spec §6).
 *
 * THE ACTIVATION KEY lives in the draft (slice 3B §11): it is minted with the draft,
 * and every change the operator makes to the form mints a new one ({@link editActivation}),
 * so a changed form is a new activation. Nothing else changes it: a step or section
 * change, a Wall visit, a poll or the sign-in overlay keep it (the flow container
 * never unmounts), and an unknown outcome keeps it, so a retry sends the same key and
 * Central answers it with the stored Admission (central/runtime.py `activate`). A
 * known outcome ends the flow, and the next draft has a new key.
 */

import { newActivationKey } from "./authoring.js";
import { sameValue } from "./flow/draftState.js";
import { flowKeys } from "./flow/instance.js";
import { ORIGIN_REFUSALS } from "./session.js";
import { minuteTime } from "./timeWords.js";

/** @typedef {import("./flow/steps.js").Step} Step */
/**
 * @typedef {"after"|"night-off"|"until-stopped"} HowLong
 * @typedef {{sceneId: string, priority: string|number|null, repeat: "ignore"|"restart",
 *            activationKey: string, frames: string[]|null, target: string|null,
 *            howLong: HowLong}} ShowNowDraft
 */

const SCENE = Object.freeze({ id: "scene", label: "Scene" });
const REVIEW = Object.freeze({ id: "review", label: "Review" });

/** @type {ReadonlyArray<Step>} */
export const SHOW_STEPS = Object.freeze([SCENE, REVIEW]);

/**
 * Which step asks each field: those of authoring.js `activationProblems`, and "repeat",
 * which Review's "Change" reaches.
 */
export const SHOW_FIELD_STEP = Object.freeze({
  scene: SCENE.id,
  frames: REVIEW.id,
  howLong: REVIEW.id,
  priority: REVIEW.id,
  repeat: REVIEW.id,
});

/** The fields under Review's Advanced (they have a stated default). */
export const SHOW_ADVANCED_FIELDS = Object.freeze(new Set(["priority", "repeat"]));

/** The Show-now flow's one instance, `#/now/show/<step>` (flow/instance.js `flowKeys`). */
export const SHOW_KEYS = flowKeys({
  section: "now",
  newFlow: "show",
  firstStep: { create: SCENE.id },
  describe: { create: "a new Show now" },
});

/** The labels of "If it is already running" (slice 3 §11; rule 3 keeps them). */
export const REPEAT_LABELS = Object.freeze({ ignore: "Leave it running", restart: "Restart it" });

/**
 * The Show-now seed: the Scene the operator last saved or picked (the shell's
 * `recentScene`) when it is still stored, the priority on its default, "Leave it
 * running", the Frames on their starting choice (`target`, the Frame of "Show now here…",
 * when given), "after" the remembered length, and a fresh activation key.
 *
 * @param {string|null} recentSceneId
 * @param {Record<string, object>} definitions the stored Scenes
 * @param {() => string} [mint] the key minter (authoring.js `newActivationKey`)
 * @param {string|null} [target] the route's `initialTarget`
 * @returns {() => ShowNowDraft}
 */
export function seedShowNow(recentSceneId, definitions, mint = newActivationKey, target = null) {
  return () => ({
    sceneId: recentSceneId !== null && definitions[recentSceneId] !== undefined ? recentSceneId : "",
    priority: null,
    repeat: "ignore",
    activationKey: mint(),
    frames: null,
    target: typeof target === "string" ? target : null,
    howLong: "after",
  });
}

/**
 * The operator's change `changes` as a draft patch (useFlowDraft `patch`): a change to
 * the form mints a new activation key; setting a value to what it already is changes
 * nothing, so the key is kept. A new Scene puts the priority and the Frames back on
 * their defaults (the new Scene's Frames).
 *
 * @param {Partial<ShowNowDraft>} changes
 * @param {() => string} [mint]
 * @returns {(value: ShowNowDraft) => Partial<ShowNowDraft>|null}
 */
export function editActivation(changes, mint = newActivationKey) {
  return (value) => {
    const changed = Object.keys(changes).some((key) => !sameValue(value[key], changes[key]));
    if (!changed) {
      return null;
    }
    const scene = "sceneId" in changes && changes.sceneId !== value.sceneId ? { priority: null, frames: null } : {};
    return { ...scene, ...changes, activationKey: mint() };
  };
}

/**
 * How an answer to the activation write (apiWrite's result, or null when the request
 * threw or timed out) ends the flow:
 *
 *  - `unknown`: no answer, or a 5xx; it may have started, so the draft and its key stay
 *    for the retry;
 *  - `known`: Central answered it, with an Admission (2xx) or by refusing it (409, 422
 *    `invalid_command`, or one of central/show_now.py `ShowNowRefusal`'s answers about the
 *    Scene, its Frames or its end: {@link REFUSAL_WORDS}); the flow ends;
 *  - `kept`: refused before it reached the Runtime (the session ended, the page's origin
 *    was refused, the request itself was refused): nothing started, and the draft and
 *    its key stay, with `text` saying why.
 *
 * @param {{ok: boolean, status: number, error: string|null}|null} result
 * @returns {{kind: "unknown"|"known"}|{kind: "kept", text: string}}
 */
export function activationAnswer(result) {
  if (result === null || result.status >= 500) {
    return { kind: "unknown" };
  }
  if (result.error === "invalid_show_now") {
    return { kind: "kept", text: REFUSAL_WORDS.invalid_show_now };
  }
  if (result.ok || result.status === 409 || result.error === "invalid_command" ||
      (result.error !== null && result.error in REFUSAL_WORDS)) {
    return { kind: "known" };
  }
  if (result.status === 401) {
    return { kind: "kept", text: "Not started: the session ended. Sign in again, then try again." };
  }
  if (result.status === 403 && ORIGIN_REFUSALS.has(result.error)) {
    return {
      kind: "kept",
      text:
        "Not started: Central refused the request from this page. Reload the console " +
        "from the address you signed in at, then try again.",
    };
  }
  return {
    kind: "kept",
    text: `Not started: ${result.error ?? `HTTP ${result.status}`}. Nothing reached Central.`,
  };
}

/**
 * Central's refusals of a Show now, in words (central/show_now.py `ShowNowRefusal`, every code
 * of the generated contract; never "Run", "Activation" or "admission"). Those about the Scene,
 * its Frames or its end end the flow; the request's own (`invalid_show_now`) keeps the draft
 * ({@link activationAnswer}).
 *
 * @type {Readonly<Record<import("./generated/contract").ShowNowRefusal, string>>}
 */
export const REFUSAL_WORDS = Object.freeze({
  unknown_scene: "Not started: this Scene no longer exists.",
  frames_not_in_scene: "Not started: a chosen Frame is no longer one of this Scene's.",
  no_night_off: "Not started: none of the chosen Frames turns off tonight. Choose another end.",
  invalid_show_now: "Not started: Central could not read the request. Nothing reached the wall.",
});

/**
 * The Frames a Show now is on: the ticked ones still among the Scene's, in the Scene's
 * order; on the starting choice, the route's Frame alone when the Scene reaches it, else
 * every Frame of the Scene (setting #85).
 *
 * @param {ShowNowDraft} value
 * @param {string[]} sceneFrames showState.js `sceneFrames` of the chosen Scene
 * @returns {string[]}
 */
export function chosenFrames(value, sceneFrames) {
  if (value.frames !== null) {
    return sceneFrames.filter((frame) => value.frames.includes(frame));
  }
  return value.target !== null && sceneFrames.includes(value.target) ? [value.target] : sceneFrames;
}

/**
 * The Frames' problem: none ticked ("Choose at least one Frame."; the button waits).
 *
 * @param {string[]} chosen {@link chosenFrames}
 * @returns {{field: string, message: string, immediate: boolean}[]}
 */
export function framesProblems(chosen) {
  return chosen.length > 0 ? [] : [{ field: "frames", message: "Choose at least one Frame.", immediate: true }];
}

/**
 * The chosen Frames with `frameId` ticked or unticked, as the draft's `frames`.
 *
 * @param {string[]} chosen {@link chosenFrames}
 * @param {string} frameId
 * @returns {string[]}
 */
export function toggledFrames(chosen, frameId) {
  return chosen.includes(frameId) ? chosen.filter((frame) => frame !== frameId) : [...chosen, frameId];
}

/**
 * The Frames in a sentence: "hall", "hall and kitchen", "hall, kitchen and den"; every
 * Frame of a Scene with more than two, "all 4 of its Frames".
 *
 * @param {string[]} chosen the chosen Frames as they are named
 * @param {string[]} sceneFrames
 * @returns {string}
 */
export function framesWords(chosen, sceneFrames) {
  if (chosen.length > 2 && chosen.length === sceneFrames.length) {
    return `all ${chosen.length} of its Frames`;
  }
  if (chosen.length <= 1) {
    return chosen[0] ?? "no Frame";
  }
  return `${chosen.slice(0, -1).join(", ")} and ${chosen[chosen.length - 1]}`;
}

/**
 * The Frames' row in Check answers: their names as {@link framesWords} says them ("hall and
 * kitchen", never recased), or "All 4 of its Frames".
 *
 * @param {string[]} chosen
 * @param {string[]} sceneFrames
 */
export function framesRow(chosen, sceneFrames) {
  const words = framesWords(chosen, sceneFrames);
  return words.startsWith("all ") ? `A${words.slice(1)}` : words;
}

/**
 * A remembered length in words: "1 hour", "2 h", "30 min" (the words of a pause's length,
 * domain/everyday-words.ts `pauseLength`; this module stays plain JavaScript, run under Node
 * by tests/test_console_show_now.py, so it cannot import that TypeScript module).
 *
 * @param {number} seconds
 */
export function lengthWords(seconds) {
  if (seconds === 3600) return "1 hour";
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  return `${Math.round(seconds / 60)} min`;
}

/** The lengths "Show now lasts" (#84) and "A pause lasts" (#86) offer under Advanced. */
export const SHOW_NOW_LENGTHS = Object.freeze([1800, 3600, 7200, 14400]);
export const PAUSE_LENGTHS = Object.freeze([900, 1800, 3600, 7200]);

/**
 * When the Show now stops, from what Central served (`GET /v1/operator/show-now/ends`: its
 * now, never this browser's clock, and the chosen Frames' next Night off): Central's now
 * plus the remembered length, the Night off, or null (until stopped, or not known yet).
 *
 * @param {HowLong} howLong
 * @param {{now: number, night_off?: number|null}|null} ends
 * @param {number} seconds the remembered length (#84)
 * @returns {number|null}
 */
export function endAt(howLong, ends, seconds) {
  if (ends === null || howLong === "until-stopped") return null;
  return howLong === "after" ? ends.now + seconds : (ends.night_off ?? null);
}

/**
 * How long's choices, in order (UX spec §6): "For 1 hour", "Until Night off, 23:00" (absent,
 * never disabled, while no chosen Frame turns off ahead), "Until I stop it".
 *
 * @param {{now: number, night_off?: number|null}|null} ends
 * @param {number} seconds
 * @returns {{value: HowLong, label: string}[]}
 */
export function howLongOptions(ends, seconds) {
  const nightOff = ends?.night_off ?? null;
  return [
    { value: "after", label: `For ${lengthWords(seconds)}` },
    ...(nightOff === null ? [] : [{ value: "night-off", label: `Until Night off, ${minuteTime(nightOff)}` }]),
    { value: "until-stopped", label: "Until I stop it" },
  ];
}

/**
 * The How long the flow sends: the draft's, unless it is "night-off" and none is offered
 * (the choice is absent then), when it falls back to "after".
 *
 * @param {ShowNowDraft} value
 * @param {{now: number, night_off?: number|null}|null} ends
 * @returns {HowLong}
 */
export function shownHowLong(value, ends) {
  return value.howLong === "night-off" && (ends?.night_off ?? null) === null ? "after" : value.howLong;
}

/**
 * How long's row in Check answers: an end as a time ("Until 22:04"), or "Until I stop it".
 *
 * @param {HowLong} howLong
 * @param {number|null} end {@link endAt}
 * @param {number} seconds
 * @returns {string}
 */
export function howLongWords(howLong, end, seconds) {
  if (howLong === "until-stopped") return "Until I stop it";
  if (end === null) return howLong === "after" ? `For ${lengthWords(seconds)}` : "Until Night off";
  return `Until ${minuteTime(end)}`;
}

/**
 * The button names the outcome (design language §7: verb and object): "Show for 1 hour",
 * "Show until 23:00", "Show until I stop it".
 *
 * @param {HowLong} howLong
 * @param {number|null} end
 * @param {number} seconds
 * @returns {string}
 */
export function showLabel(howLong, end, seconds) {
  if (howLong === "after") return `Show for ${lengthWords(seconds)}`;
  if (howLong === "until-stopped" || end === null) return "Show until I stop it";
  return `Show until ${minuteTime(end)}`;
}

/**
 * The request (central/show_now.py `ShowNowRequest`): the Scene on exactly the chosen
 * Frames, with its end.
 *
 * @param {ShowNowDraft} value
 * @param {{frames: string[], howLong: HowLong, seconds: number, priority: number}} asked
 */
export function showNowBody(value, { frames, howLong, seconds, priority }) {
  return {
    scene_id: value.sceneId,
    activation_id: value.activationKey,
    frame_ids: frames,
    end: howLong === "after" ? { kind: "after", seconds } : { kind: howLong },
    priority,
    repeat: value.repeat,
  };
}

/**
 * The outcome line once it started: "Showing “garden” on hall and kitchen until 22:04.";
 * "… until you stop it." with no end.
 *
 * @param {string} sceneId
 * @param {string} frames {@link framesWords}
 * @param {number|null} end the Run's end as Central serves it
 * @returns {string}
 */
export function startedSentence(sceneId, frames, end) {
  return `Showing “${sceneId}” on ${frames} ${end === null ? "until you stop it" : `until ${minuteTime(end)}`}.`;
}

/**
 * The priority the form shows and sends: the operator's own, or the default.
 *
 * @param {ShowNowDraft} value
 * @param {number} covering showState.js `coveringPriority` of the Scene's frames
 * @returns {string|number}
 */
export function shownPriority(value, covering) {
  return value.priority === null ? covering : value.priority;
}
