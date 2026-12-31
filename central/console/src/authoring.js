/**
 * Authoring rules (pass 2 slice 3 §5, §6): the one id rule, ids derived from
 * names, and every form's problems. Pure — no React, no fetch.
 *
 * The operator names; the console derives the id. A problem is
 * `{field, message}`: `field` names the form control it belongs to, `message`
 * is the sentence shown beside it and in the submit summary. `immediate`
 * problems show before the field is edited (a name with no usable id).
 *
 * @typedef {{field: string, message: string, immediate?: boolean}} Problem
 */

import { CONSTANTS } from "./generated/contract.ts";
import { frameOf, toTarget } from "./join.js";
import { IDENTIFIER_PATTERN } from "./routes.js";
import { sourceName } from "./sourceNames.js";

// The API identifier rule is routes.js `IDENTIFIER_PATTERN` (re-exported here).
export { IDENTIFIER_PATTERN };

// A derived id is cut here, leaving room for a window suffix `-NN` (§7).
const DERIVED_ID_LENGTH = 96;

export const NON_LATIN_REASON =
  "This name needs a Latin letter or digit for its id; type an id.";

const ID_RULE =
  "An id starts with a letter or digit, then letters, digits, -, _, . or :; up to 128.";

/**
 * The id a name saves under: NFKD, marks dropped, lowercased, each run of
 * characters outside `a-z0-9` becomes `-`, trimmed of `-`, cut at 96.
 * "Family Evening" → "family-evening". Null when nothing usable is left
 * (「夕方」): the operator must type an id.
 *
 * @param {string} name
 * @returns {string|null}
 */
export function idFromName(name) {
  const id = name
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, DERIVED_ID_LENGTH)
    .replace(/-+$/, "");
  return id === "" ? null : id;
}

/**
 * The id a draft saves under: the typed id once the operator opened the Id
 * field (`idOverride` not null), otherwise the one derived from its name.
 *
 * @param {{name: string, idOverride: string|null}} draft
 * @returns {string|null}
 */
export function draftId({ name, idOverride }) {
  return idOverride !== null ? idOverride.trim() : idFromName(name);
}

/**
 * The problems every named form shares (§6 "All"): a name, a usable id, and no
 * collision with an existing id of the same kind. The collision sits on the
 * field that decides the id.
 *
 * @param {string} kind "Scene" or "Program"
 * @param {{name: string, idOverride: string|null}} draft
 * @param {Set<string>} existingIds
 * @returns {Problem[]}
 */
export function identityProblems(kind, draft, existingIds) {
  const problems = [];
  const named = draft.name.trim() !== "";
  if (!named) {
    problems.push({ field: "name", message: "Enter a name." });
  }
  const id = draftId(draft);
  if (draft.idOverride === null) {
    if (named && id === null) {
      problems.push({ field: "id", message: NON_LATIN_REASON, immediate: true });
    }
  } else if (id === "" || !IDENTIFIER_PATTERN.test(id)) {
    problems.push({ field: "id", message: ID_RULE });
    return problems;
  }
  if (id !== null && existingIds.has(id)) {
    problems.push({
      field: draft.idOverride !== null ? "id" : "name",
      message: `A ${kind} called ${id} already exists; choose another name.`,
    });
  }
  return problems;
}

/**
 * The labels of a Scene's playback fields (slice 3 §4): the one wording wherever they
 * are asked (CycleInput.jsx, SceneSettings.jsx), answered (the Scene flow's Review) or
 * named (Reload), the Playback step's Advanced summary included (one name per setting; the
 * designer review of follow-ups C2 renamed "Seconds per cycle" and "Keep playing until the
 * Program ends", whose words were internal). Five are delivery 1x's (settings catalogue #41, #62–#65); the last three are
 * roadmap 5a's selection (#43 Order, #44 Don't repeat within, and the one Crop limit row).
 */
export const PLAYBACK_LABELS = Object.freeze({
  cycle: "Each photo shows for",
  cycleHint: "Videos play to the end.",
  cycleHintLongest: "Videos play to the end, and a photo beside a longer video stays until it does.",
  cycleHintShortest: "Beside a video, a photo leaves when the shortest video ends.",
  loop: "Keep repeating",
  pace: "When Frames move on",
  leader: "Which video leads",
  endsEarly: "When a video ends early",
  transition: "Transition",
  fade: "Fade between photos",
  ending: "How it ends",
  endingSeconds: "Ending length",
  keepLastPhoto: "Keep the last photo up",
  keepTogether: "Keep these Frames together",
  order: "Order",
  noRepeatDays: "Don't repeat within",
  cropLimit: "Crop limit",
});

/**
 * When a Scene's Frames move on (decision 0054, central/wall_plan/pace.py `Pace`), as stored: one
 * tagged value, so a setting that means nothing beside the others is never held. "In step": photos
 * together, a video to its end, then its Frame rejoins; "Each on its own": each when its own picture
 * ends; "One video leads": all together, when the longest or the shortest one ends, a shorter video
 * showing its last picture, its first, or playing again until the longest does.
 *
 * @typedef {"hold_last"|"show_first"|"loop"} EndsEarly
 * @typedef {{kind: "in_step"}|{kind: "each_on_its_own"}
 *           |{kind: "one_video_leads", leader: "longest", ends_early: EndsEarly}
 *           |{kind: "one_video_leads", leader: "shortest"}} Pace
 */
export const ENDS_EARLY = Object.freeze(["hold_last", "show_first", "loop"]);

/** The longest leads until a person picks the shortest, and a shorter video keeps its last picture. */
const LONGEST_LEADS = Object.freeze({ kind: "one_video_leads", leader: "longest", ends_early: "hold_last" });

/** Each choice of "When Frames move on", with its own settings at their defaults. */
export const PACES = Object.freeze({
  in_step: Object.freeze({ kind: "in_step" }),
  each_on_its_own: Object.freeze({ kind: "each_on_its_own" }),
  one_video_leads: LONGEST_LEADS,
});

/** Each choice of "Which video leads", with its own setting at its default. */
export const LEADERS = Object.freeze({
  longest: LONGEST_LEADS,
  shortest: Object.freeze({ kind: "one_video_leads", leader: "shortest" }),
});

/** What a photo's seconds mean beside a video at this pace, under "Each photo shows for". */
export function cycleHint(pace) {
  if (pace.kind !== "one_video_leads") return PLAYBACK_LABELS.cycleHint;
  return pace.leader === "longest" ? PLAYBACK_LABELS.cycleHintLongest : PLAYBACK_LABELS.cycleHintShortest;
}

/**
 * How a Scene ends (settings catalogue #62, #63), as its outro: "none" (no outro), "black"
 * (an opaque black outro covering what plays beneath) or "fade" (one more photo per Frame
 * that fades out, revealing what plays beneath).
 *
 * @typedef {"none"|"black"|"fade"} Ending
 */
export const ENDINGS = Object.freeze(["none", "black", "fade"]);

/**
 * How one photo gives way to the next (central/runtime.py `TransitionStyle`, owner 2026-10-15:
 * "Let's make cross fade an option"): "cross_fade", the next photo dissolves in over the
 * current one, which stays at full until it is fully in; or "fade_out_and_in", through black
 * (or what plays beneath), half the seconds each way.
 *
 * @typedef {"cross_fade"|"fade_out_and_in"} TransitionStyle
 */
export const TRANSITION_STYLES = Object.freeze(["cross_fade", "fade_out_and_in"]);

/**
 * The seconds of each photo a Transition must leave free (contracts/models.py `PREPARE_SECONDS`,
 * from the generated contract): Central refuses a fade longer than each photo's seconds less this
 * (`Scene.check_transition`), so a Player never holds more than two photos per screen while it
 * gets the next one ready.
 */
export const TRANSITION_FREE_SECONDS = CONSTANTS.TRANSITION_FREE_SECONDS;

/**
 * How a Scene's Frames pick from its photos (roadmap 5a, central/wall_plan/selection.py
 * `Order`): shuffled, reshuffled once every photo has had its turn; oldest first; newest
 * first; or photos taken on today's date in earlier years first.
 *
 * @typedef {"shuffle"|"chronological"|"newest_first"|"on_this_day"} Order
 */
export const ORDERS = Object.freeze(["shuffle", "chronological", "newest_first", "on_this_day"]);

/**
 * The ranges of the Scene settings with one. The selection's are central/wall_plan/selection.py's
 * bounds (pinned by tests/test_console_flow.py): Don't repeat within, whole days 0–365; Crop
 * limit, a fraction 0.05–0.60, set in whole percent (the step).
 */
export const SETTING_RANGES = Object.freeze({
  fadeSeconds: Object.freeze({ min: 0, max: 5, step: 0.5 }),
  endingSeconds: Object.freeze({ min: 0.5, max: 10, step: 0.5 }),
  noRepeatDays: Object.freeze({ min: 0, max: 365, step: 1 }),
  cropLimit: Object.freeze({ min: 0.05, max: 0.6, step: 0.01 }),
});

/** Whether `value` is one the setting's control can show exactly (in range, on a step). */
export function inRange(value, { min, max, step }) {
  const number = Number(value);
  const steps = (number - min) / step;
  // A step of 0.01 is not exact in binary: 0.3 is 25.000000000000004 steps above 0.05.
  return number >= min && number <= max && Math.abs(steps - Math.round(steps)) < 1e-9;
}

/** A crop limit (a fraction) in whole percent, as its control and Review show it: 0.35 → 35. */
export function cropPercent(cropLimit) {
  return Math.round(Number(cropLimit) * 100);
}

/**
 * A Scene draft's problems (§6 Scene), in form order. Editing a stored Scene
 * (§13) keeps its stored id, so there is no name, id or collision to check.
 *
 * A hand-picked frame whose candidates were read and are empty (`noMedia`) has
 * nothing to choose: its problem belongs to the frame choice (field `targets`), and so
 * does one whose screen size is not known yet (`unsized`), which Central judges nothing for.
 *
 * @param {{name: string, idOverride: string|null, mode: "live"|"authored",
 *          sourceRefs: string[], targets: string[], cycleSeconds: string|number,
 *          selections: Record<string, string>, loadingMedia?: boolean,
 *          noMedia?: string[], unsized?: string[]}} draft
 * @param {Set<string>} existingIds the stored Scene ids
 * @param {{editing?: boolean}} [options]
 * @returns {Problem[]}
 */
export function sceneProblems(draft, existingIds, { editing = false } = {}) {
  const problems = editing ? [] : identityProblems("Scene", draft, existingIds);
  if (draft.sourceRefs.length === 0) {
    problems.push({ field: "source", message: "Choose a Source." });
  }
  if (draft.targets.length === 0) {
    problems.push({ field: "targets", message: "Choose at least one frame." });
  }
  if (!(Number(draft.cycleSeconds) > 0)) {
    problems.push({ field: "cycle", message: `${PLAYBACK_LABELS.cycle}: choose more than 0 seconds.` });
  } else if (Number(draft.fadeSeconds) > 0
      && Number(draft.fadeSeconds) > Number(draft.cycleSeconds) - TRANSITION_FREE_SECONDS) {
    // Central's refusal ("transition_too_long", central/runtime.py `Scene.check_transition`).
    const most = Math.max(0, Number(draft.cycleSeconds) - TRANSITION_FREE_SECONDS);
    problems.push({
      field: "fade",
      message:
        `${PLAYBACK_LABELS.fade} must leave ${TRANSITION_FREE_SECONDS} s of each photo ` +
        `without a fade: at most ${most} s.`,
    });
  }
  if (draft.ending === "fade" && draft.transitionStyle === "fade_out_and_in"
      && Number(draft.endingSeconds) < Number(draft.fadeSeconds) / 2) {
    // Fade out and in brings the ending's photo up over half the fade, inside the ending (a
    // cross-fade brings it in over the last photo, before the ending starts).
    problems.push({
      field: "endingSeconds",
      message: `${PLAYBACK_LABELS.endingSeconds} must be at least half of ${PLAYBACK_LABELS.fade}.`,
    });
  }
  if (!inRange(draft.noRepeatDays, SETTING_RANGES.noRepeatDays) || String(draft.noRepeatDays).trim() === "") {
    const { min, max } = SETTING_RANGES.noRepeatDays;
    problems.push({
      field: "noRepeatDays",
      message: `${PLAYBACK_LABELS.noRepeatDays} must be a whole number of days from ${min} to ${max}.`,
    });
  }
  if (draft.mode === "authored") {
    const named = draft.named ?? ((frameId) => frameId);
    for (const frameId of draft.targets) {
      if (draft.selections[frameId]) {
        continue;
      }
      if (draft.loadingMedia) {
        // While a frame's candidates are read, that is the state to say (§6).
        problems.push({ field: `media:${frameId}`, message: "Loading compatible media…" });
      } else if (draft.unsized?.includes(frameId)) {
        // Central judges no photo for a Frame whose screen size is not known (decision 0030).
        problems.push({
          field: "targets",
          message:
            `No candidates for ${named(frameId)} yet: its screen size is not known yet. ` +
            "Choose another frame, or wait until its Node reports its screen.",
        });
      } else if (draft.noMedia?.includes(frameId)) {
        problems.push({
          field: "targets",
          message:
            `No compatible media for ${named(frameId)} in ${sourceName(draft.sourceRefs[0])}. ` +
            "Choose another frame, or another Source.",
        });
      } else {
        problems.push({ field: `media:${frameId}`, message: `Choose media for ${named(frameId)}.` });
      }
    }
  }
  return problems;
}

/**
 * Build the save {path, body} for the given authoring mode (the 14a/14b seam).
 * "live": the plain scene route with the Scene as the body; every media Contribution
 * carries the Scene's Photo sources, in the order chosen (roadmap 4, #36: the Scene plays
 * the photos of all of them). "authored": the authored route with a {scene, source_ref,
 * asset_ids} body — one media Contribution per target Frame carrying that Frame's chosen
 * asset ref, chosen from the first Source.
 * `revision` is 1 for a new Scene; an edit sends the stored revision + 1 (§13).
 *
 * Delivery 1x's settings (an omitted one writes what the console always wrote):
 * - `pace`: the Scene's `pace`, as it is stored ({@link Pace});
 * - `transitionStyle` and `fadeSeconds` (#40, #41): the Scene's `transition`, its style and
 *   seconds (Central turns it into each photo's fades, central/runtime.py `_transition_at`);
 * - `ending` and `endingSeconds` (#62, #63): the outro. "black" is one opaque black
 *   Contribution per Frame; "fade" is one more media Contribution per Frame, from the same
 *   photos, which enters by the transition and then fades out. Either keeps
 *   nothing after it (`after_end: "keep_nothing"`): the Frame is black once it has shown;
 * - `keepLastPhoto` (#64): every body Contribution keeps its photo after it
 *   (`after_end: "keep_this_photo"`);
 * - `keepTogether` (#65): the Scene's `protect_frames`;
 * - `order`, `noRepeatDays` and `cropLimit` (roadmap 5a): the Scene's `selection`, always
 *   written (`crop_limit` is the fraction, never the percent the control shows).
 *
 * @param {"live"|"authored"} mode
 * @param {{sceneId: string, sourceRefs: string[], targetIds: string[], cycleSeconds: number,
 *          loop: boolean, selections?: Record<string,string>, revision?: number, pace?: Pace,
 *          transitionStyle?: TransitionStyle, fadeSeconds?: number, ending?: Ending, endingSeconds?: number,
 *          keepLastPhoto?: boolean, keepTogether?: boolean, order?: Order,
 *          noRepeatDays?: number|string, cropLimit?: number}} draft
 * @returns {{path: string, body: object}}
 */
export function buildSave(
  mode,
  {
    sceneId, sourceRefs, targetIds, cycleSeconds, loop, selections = {}, revision = 1,
    pace = SCENE_DEFAULTS.pace, transitionStyle = SCENE_DEFAULTS.transition.style, fadeSeconds = 0, ending = "none", endingSeconds = 0, keepLastPhoto = true, keepTogether = false,
    order = SCENE_DEFAULTS.selection.order, noRepeatDays = SCENE_DEFAULTS.selection.no_repeat_days,
    cropLimit = SCENE_DEFAULTS.selection.crop_limit,
  },
) {
  if (mode !== "live" && mode !== "authored") {
    throw new Error(`unsupported scene authoring mode: ${mode}`);
  }
  // What each Frame shows: an authored Scene's chosen asset ref (never a live source_ref),
  // or a live Scene's Source. `target` is the verified string "frame:<id>" (design §1b);
  // role carries the frame id.
  const media = (frameId) => (mode === "authored"
    ? { asset_refs: [selections[frameId]] }
    : { source_refs: [...sourceRefs] });
  const contributions = targetIds.map((frameId) => ({
    target: toTarget(frameId),
    role: frameId,
    kind: "media",
    ...media(frameId),
    ...(keepLastPhoto ? { after_end: "keep_this_photo" } : {}),
  }));
  const scene = {
    scene_id: sceneId, revision, cycle_seconds: cycleSeconds, loop, contributions, pace: { ...pace },
    transition: { style: transitionStyle, seconds: Number(fadeSeconds) },
    selection: {
      order, no_repeat_days: Number(noRepeatDays),
      // null: the Scene follows the house crop limit (Settings › Photo fit, follow-ups B1).
      crop_limit: cropLimit === null || cropLimit === undefined ? null : Number(cropLimit),
    },
  };
  if (ending !== "none") {
    const seconds = Number(endingSeconds);
    scene.outro_seconds = seconds;
    scene.outro_contributions = targetIds.map((frameId) => (ending === "black"
      ? { target: toTarget(frameId), role: frameId, kind: "black", after_end: "keep_nothing" }
      : { target: toTarget(frameId), role: frameId, kind: "media", ...media(frameId),
          after_end: "keep_nothing" }));
  }
  if (keepTogether) {
    scene.protect_frames = true;
  }
  if (mode === "authored") {
    // The asset_ids list is the de-duplicated set of chosen refs the authored route persists.
    const assetIds = [...new Set(targetIds.map((frameId) => selections[frameId]))];
    return {
      path: `/v1/operator/scenes/${encodeURIComponent(sceneId)}/authored`,
      body: { scene, source_ref: sourceRefs[0], asset_ids: assetIds },
    };
  }
  return { path: `/v1/operator/scenes/${encodeURIComponent(sceneId)}`, body: scene };
}

// --- Editing a stored Scene (§13): only when the round trip is lossless.

// central/runtime.py model defaults (`Scene`, `Contribution`): a stored Scene
// is compared with the console's rebuild of it after both are filled with
// these, so a field left at its default never withholds Edit. A pytest pins
// both literals to the models (tests/test_operator_runtime.py).
export const SCENE_DEFAULTS = {
  "revision": 1,
  "contributions": [],
  "children": [],
  "cycle_seconds": 30,
  "loop": false,
  "duration_seconds": null,
  "outro_seconds": 0,
  "outro_contributions": [],
  "protect_frames": false,
  "selection": {
    "order": "shuffle",
    "no_repeat_days": 7,
    "crop_limit": null
  },
  "pace": {
    "kind": "in_step"
  },
  "transition": {
    "style": "cross_fade",
    "seconds": 0
  }
};

export const CONTRIBUTION_DEFAULTS = {
  "kind": "media",
  "role": null,
  "source_refs": [],
  "asset_refs": [],
  "opacity": 1,
  "after_end": "leave_as_is",
  "ramp_from": 0,
  "ramp_to": 0
};

/**
 * The defaults of the Scene settings the console sets (settings catalogue): Frames in
 * step (decision 0054); a 1.5 s
 * cross-fade between photos (#40, #41; owner 2026-10-15, "Yes" to saved Scenes cross-fading); no ending (#62, #63: the catalogue's "dissolve 3 s" and "black" are
 * one choice in the built model and disagree, so the built behaviour stays until the owner
 * picks); 3 s once an ending is chosen; the last photo kept up (#64); Frames not held
 * together (#65); and the selection's order and no-repeat, which are the Scene model's own
 * ({@link SCENE_DEFAULTS}`.selection`: shuffle, 7 days). The crop limit is the model's own
 * default, null: a new Scene follows the house crop limit (Settings › Photo fit; follow-ups B1
 * and C1), so the value lives in one place until a Scene sets its own.
 */
export const SCENE_SETTING_DEFAULTS = Object.freeze({
  pace: PACES[SCENE_DEFAULTS.pace.kind],
  transitionStyle: SCENE_DEFAULTS.transition.style,
  fadeSeconds: 1.5,
  ending: "none",
  endingSeconds: 3,
  keepLastPhoto: true,
  keepTogether: false,
  order: SCENE_DEFAULTS.selection.order,
  noRepeatDays: SCENE_DEFAULTS.selection.no_repeat_days,
  cropLimit: SCENE_DEFAULTS.selection.crop_limit,
});

export const UNAUTHORABLE_REASON =
  "Uses features the console can't edit yet (child Scenes, see-through photos, " +
  "different settings per Frame, or values outside its ranges).";

/** A Scene with every omitted Scene and Contribution field at its model default. */
export function normalizeScene(scene) {
  const contribution = (entry) => ({ ...CONTRIBUTION_DEFAULTS, ...entry });
  const filled = { ...SCENE_DEFAULTS, ...scene };
  return {
    ...filled,
    contributions: filled.contributions.map(contribution),
    outro_contributions: filled.outro_contributions.map(contribution),
  };
}

/** One JSON text per value, whatever the key order. */
function canonical(value) {
  if (Array.isArray(value)) {
    return `[${value.map(canonical).join(",")}]`;
  }
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/**
 * A stored Scene as the authoring form's draft: authored when its first
 * Contribution names assets, otherwise live from its first Source. An authored
 * Scene does not store its Source, so the operator picks it again.
 *
 * Its `pace` is taken as it is stored. Delivery 1x's settings are read from the Scene's transition (its style and the fade), the
 * first Contribution (keep the last photo) and the first outro Contribution (how it ends); a Scene whose other Contributions differ
 * does not rebuild to itself, so {@link editableDraft} withholds Edit. Roadmap 5a's are its
 * `selection` (the model's default when it has none).
 *
 * @param {object} scene a served Scene definition
 * @returns {{mode: "live"|"authored", sourceRefs: string[], targetIds: string[],
 *            cycleSeconds: number, loop: boolean, selections: Record<string, string>, pace: Pace,
 *            transitionStyle: TransitionStyle, fadeSeconds: number, ending: Ending,
 *            endingSeconds: number, keepLastPhoto: boolean, keepTogether: boolean,
 *            order: Order, noRepeatDays: number, cropLimit: number}}
 */
export function decodeScene(scene) {
  const {
    contributions, cycle_seconds: cycleSeconds, loop, outro_seconds: outroSeconds,
    outro_contributions: outro, protect_frames: keepTogether, pace, selection, transition,
  } = normalizeScene(scene);
  const authored = contributions.length > 0 && contributions[0].asset_refs.length > 0;
  const frameIdOf = (entry) => frameOf(entry.target) ?? entry.target;
  const first = contributions[0];
  const ending = outroSeconds === 0 ? "none" : outro[0]?.kind === "black" ? "black" : "fade";
  return {
    mode: authored ? "authored" : "live",
    sourceRefs: authored ? [] : [...(first?.source_refs ?? [])],
    targetIds: contributions.map(frameIdOf),
    cycleSeconds,
    loop,
    selections: authored
      ? Object.fromEntries(contributions.map((entry) => [frameIdOf(entry), entry.asset_refs[0]]))
      : {},
    pace,
    transitionStyle: transition.style,
    fadeSeconds: transition.seconds,
    ending,
    endingSeconds: ending === "none" ? SCENE_SETTING_DEFAULTS.endingSeconds : outroSeconds,
    keepLastPhoto: first ? first.after_end === "keep_this_photo" : SCENE_SETTING_DEFAULTS.keepLastPhoto,
    keepTogether,
    order: selection.order,
    noRepeatDays: selection.no_repeat_days,
    cropLimit: selection.crop_limit,
  };
}

/**
 * The draft to edit a stored Scene with, or null when the console cannot
 * author it losslessly (§13): the Scene must equal `buildSave(decodeScene(it))`
 * apart from `revision`, both sides filled with the model defaults. Anything
 * else — child Scenes, opacity, settings that differ per Frame,
 * several Sources — would be dropped by a save, so Edit is withheld with
 * {@link UNAUTHORABLE_REASON}.
 *
 * @param {object} scene a served Scene definition
 * @returns {ReturnType<typeof decodeScene>|null}
 */
export function editableDraft(scene) {
  const draft = decodeScene(scene);
  // A value the controls cannot show exactly (a 12 s ending, a 1.3 s fade, a 33.3 % crop
  // limit) would be moved by the first touch, so such a Scene is not the console's to edit.
  if (!TRANSITION_STYLES.includes(draft.transitionStyle)
      || !inRange(draft.fadeSeconds, SETTING_RANGES.fadeSeconds)
      || (draft.ending !== "none" && !inRange(draft.endingSeconds, SETTING_RANGES.endingSeconds))
      || !ORDERS.includes(draft.order)
      || !inRange(draft.noRepeatDays, SETTING_RANGES.noRepeatDays)
      // null: the Scene follows the house crop limit (follow-ups B1), which it keeps on save.
      || (draft.cropLimit !== null && !inRange(draft.cropLimit, SETTING_RANGES.cropLimit))) {
    return null;
  }
  const { body } = buildSave(draft.mode, { ...draft, sceneId: scene.scene_id });
  const rebuilt = draft.mode === "authored" ? body.scene : body;
  const comparable = (value) => canonical({ ...normalizeScene(value), revision: 0 });
  return comparable(rebuilt) === comparable(scene) ? draft : null;
}

/**
 * A Scene draft (flow design §7 J4): its kind (`mode`), name and id, Source, target
 * frames, per-frame choices, cycle and loop, delivery 1x's settings and roadmap 5a's
 * selection ({@link buildSave}; `noRepeatDays` as typed, `cropLimit` a fraction),
 * and the stored `revision` it was seeded from (null for a new Scene; the flow's
 * `baseRevision`).
 *
 * @typedef {{mode: "live"|"authored", name: string, idOverride: string|null,
 *            sourceRefs: string[], targets: string[], selections: Record<string, string>,
 *            cycleSeconds: string|number, loop: boolean, pace: Pace,
 *            transitionStyle: TransitionStyle, fadeSeconds: number,
 *            ending: Ending, endingSeconds: number, keepLastPhoto: boolean,
 *            keepTogether: boolean, order: Order, noRepeatDays: number|string,
 *            cropLimit: number, revision: number|null}} SceneDraft
 */

/**
 * A new Scene's defaults, each with its source: live from a Source; 30 s per
 * cycle; loop on, so a Scene keeps playing until its Program ends (slice 3 Question 1);
 * delivery 1x's settings at {@link SCENE_SETTING_DEFAULTS}.
 *
 * @type {Readonly<SceneDraft>}
 */
export const NEW_SCENE_DRAFT = Object.freeze({
  mode: "live",
  name: "",
  idOverride: null,
  sourceRefs: Object.freeze([]),
  targets: Object.freeze([]),
  selections: Object.freeze({}),
  cycleSeconds: 30,
  loop: true,
  ...SCENE_SETTING_DEFAULTS,
  revision: null,
});

/**
 * The draft to edit a stored Scene with, under its stored revision, or null when the
 * console cannot author it losslessly ({@link editableDraft}). The name is not
 * stored, so it stays empty: an edit keeps the stored id.
 *
 * @param {object} scene a served Scene definition
 * @returns {SceneDraft|null}
 */
export function sceneEditDraft(scene) {
  const draft = editableDraft(scene);
  if (draft === null) {
    return null;
  }
  const { targetIds, ...rest } = draft;
  return { ...NEW_SCENE_DRAFT, ...rest, targets: targetIds, revision: normalizeScene(scene).revision };
}

/** Whether a field value is a whole number (a priority). */
function isWhole(value) {
  return String(value).trim() !== "" && Number.isInteger(Number(value));
}

/**
 * An activation draft's problems (§6, §11).
 *
 * @param {{sceneId: string, priority: string|number}} draft
 * @returns {Problem[]}
 */
export function activationProblems({ sceneId, priority }) {
  const problems = [];
  if (sceneId === "") {
    problems.push({ field: "scene", message: "Choose a Scene." });
  }
  if (!isWhole(priority)) {
    problems.push({ field: "priority", message: "Priority must be a whole number." });
  }
  return problems;
}

/**
 * A fresh activation id, never shown: `console-<base36 ms>-<8 hex>` (§5).
 * Minted when the draft changes or after a definite outcome, and REUSED on a
 * retry after "outcome unknown": Central answers a known id with its stored
 * Admission (central/runtime.py `activate`), so a retry cannot start twice.
 *
 * @returns {string}
 */
export function newActivationKey() {
  const random = crypto.getRandomValues(new Uint32Array(1))[0].toString(16).padStart(8, "0");
  return `console-${Date.now().toString(36)}-${random}`;
}
