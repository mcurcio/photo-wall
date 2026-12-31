import React from "react";

import {
  cropPercent, ENDS_EARLY, LEADERS, ORDERS, PACES, PLAYBACK_LABELS, SCENE_SETTING_DEFAULTS, SETTING_RANGES, TRANSITION_STYLES,
} from "./authoring.js";
import { SettingRow } from "./patterns/setting-row.tsx";
import { NumberInput } from "./ui/field.tsx";
import { SegmentedControl } from "./ui/segmented-control.tsx";
import { Slider } from "./ui/slider.tsx";
import { Inline } from "./ui/stack.tsx";
import { Switch } from "./ui/switch.tsx";

/**
 * Delivery 1x's Scene settings (roadmap 1x; settings catalogue #41, #62–#65): what Central
 * already plays but the console could not reach; and roadmap 5a's selection (#43 Order, #44
 * Don't repeat within, the one Crop limit row). Each is a `SettingRow` with its catalogue
 * default and Reset, on the Scene flow's Playback step: Pace (decision 0054), Timing (the fade), Ending, the
 * selection, and two under Advanced. The flow's Save is their save model (a Scene edit applies from the next
 * start, requirements › live media compatibility).
 *
 * Each row sits in an element with the flow's field id (`problems.idFor`), so a problem or
 * Review's "Change" focuses its control (Field.jsx `fieldControl`); a field's reason is the
 * row's error, which describes its control.
 *
 * @typedef {import("./authoring.js").SceneDraft} SceneDraft
 * @typedef {{value: SceneDraft, patch: (partial: Partial<SceneDraft>) => void,
 *            problems: ReturnType<typeof import("./Field.jsx").useProblems>}} RowsProps
 */

const D = SCENE_SETTING_DEFAULTS;

/** Seconds in words: "Off" for none, else "1.5 s". */
export function secondsWords(seconds) {
  const value = Number(seconds);
  return value > 0 ? `${value} s` : "Off";
}

/** An on/off value in words: the one wording for every on/off setting (summary, Review, defaults). */
export function onOff(value) {
  return value ? "On" : "Off";
}

/** When Frames move on, in the words the control and Review use (decision 0054). */
export const PACE_LABELS = Object.freeze({
  in_step: "In step", each_on_its_own: "Each on its own", one_video_leads: "One video leads",
});
export const LEADER_LABELS = Object.freeze({ longest: "The longest", shortest: "The shortest" });
export const ENDS_EARLY_LABELS = Object.freeze({
  hold_last: "Hold the last picture", show_first: "Show the first picture", loop: "Loop",
});

const options = (values, labels) => Object.freeze(values.map((value) => ({ value, label: labels[value] })));
const PACE_OPTIONS = options(Object.keys(PACES), PACE_LABELS);
const LEADER_OPTIONS = options(Object.keys(LEADERS), LEADER_LABELS);
const ENDS_EARLY_OPTIONS = options(ENDS_EARLY, ENDS_EARLY_LABELS);

// What each choice does, as its row's help.
const PACE_HELP = Object.freeze({
  in_step: "Photos change together. A video plays to its end, then its Frame joins the others again.",
  each_on_its_own: "Each Frame changes when its own photo or video is over, whatever the others show.",
  one_video_leads: "Every Frame changes at the same moment. With only photos showing, after a photo's time.",
});
const LEADER_HELP = Object.freeze({
  longest: "Frames change when the longest picture is over, a photo's time included. Nothing is cut.",
  shortest: "Frames change when the shortest video ends. Longer videos are cut there, and photos leave with it.",
});

/** A pace in Review's words: "In step", or "One video leads: the longest. When a video ends early: loop". */
export function paceWords(pace) {
  if (pace.kind !== "one_video_leads") return PACE_LABELS[pace.kind];
  const leads = `${PACE_LABELS.one_video_leads}: ${LEADER_LABELS[pace.leader].toLowerCase()}`;
  return pace.leader === "longest"
    ? `${leads}. ${PLAYBACK_LABELS.endsEarly}: ${ENDS_EARLY_LABELS[pace.ends_early].toLowerCase()}`
    : leads;
}

/** How one photo gives way to the next, in the words the control and Review use. */
export const TRANSITION_LABELS = Object.freeze({ cross_fade: "Cross-fade", fade_out_and_in: "Fade out and in" });

const TRANSITION_OPTIONS = Object.freeze(
  TRANSITION_STYLES.map((value) => ({ value, label: TRANSITION_LABELS[value] })),
);

/** The fade between photos in Review's words: "Off", or "Cross-fade, 1.5 s". */
export function transitionWords({ transitionStyle, fadeSeconds }) {
  return Number(fadeSeconds) > 0
    ? `${TRANSITION_LABELS[transitionStyle ?? D.transitionStyle]}, ${secondsWords(fadeSeconds)}`
    : secondsWords(fadeSeconds);
}

// What each style does, as the fade row's help.
const TRANSITION_HELP = Object.freeze({
  cross_fade: "The next photo appears over the current one, which stays until the next is fully in.",
  fade_out_and_in: "Each photo fades out and the next fades in, through black or what plays beneath.",
});

/** How a Scene ends, in the words the control and Review use. */
export const ENDING_LABELS = Object.freeze({ none: "Stops", black: "Black", fade: "Fades out" });

const ENDING_OPTIONS = Object.freeze(
  ["none", "black", "fade"].map((value) => ({ value, label: ENDING_LABELS[value] })),
);

/** How a Scene ends in Review's words: "Stops", or "Black for 3 s". */
export function endingWords({ ending, endingSeconds }) {
  return ending === "none" ? ENDING_LABELS.none : `${ENDING_LABELS[ending]} for ${secondsWords(endingSeconds)}`;
}

/** How a Scene picks its photos, in the words the control and Review use. */
export const ORDER_LABELS = Object.freeze({
  shuffle: "Shuffle",
  chronological: "Oldest first",
  newest_first: "Newest first",
  on_this_day: "On this day",
});

const ORDER_OPTIONS = Object.freeze(ORDERS.map((value) => ({ value, label: ORDER_LABELS[value] })));

/** Days in words: "Off" for none, "1 day", else "7 days". */
export function daysWords(days) {
  const value = Number(days);
  return value === 0 ? "Off" : value === 1 ? "1 day" : `${value} days`;
}

/**
 * A crop limit (a fraction) in words: "35 %"; null (the Scene follows the house crop limit,
 * follow-ups B1) is "House setting".
 */
export function cropWords(cropLimit) {
  return cropLimit === null || cropLimit === undefined
    ? "House setting"
    : `${cropPercent(cropLimit)} %`;
}

/** The element a field's problem and "Change" focus. */
function FieldSlot({ problems, field, children }) {
  return <div id={problems.idFor(field)}>{children}</div>;
}

/** A field's reason, as the row's error (or none). */
function reason(problems, field) {
  return problems.reasonFor(field) ?? undefined;
}

/**
 * Pace (decision 0054): "When Frames move on"; with One video leads, "Which video leads", and with
 * the longest, "When a video ends early". The draft holds the stored value, so a choice brings its
 * own settings at their defaults and drops the other's.
 *
 * @param {RowsProps} props
 */
export function PaceRows({ value, patch, problems }) {
  const { pace } = value;
  const row = (field, chosen, choices, help, fallback, choose) => (
    <FieldSlot problems={problems} field={field}>
      <SettingRow
        kind="content"
        label={PLAYBACK_LABELS[field]}
        help={help}
        defaultLabel={`Default: ${choices.find((choice) => choice.value === fallback)?.label}`}
        onReset={chosen === fallback ? undefined : () => choose(fallback)}
        state="idle"
        control={
          <SegmentedControl label={PLAYBACK_LABELS[field]} value={chosen} options={choices}
            onChange={choose} layout="stack" />
        }
      />
    </FieldSlot>
  );
  return (
    <section aria-label="Pace">
      {row("pace", pace.kind, PACE_OPTIONS, PACE_HELP[pace.kind], D.pace.kind,
        (kind) => patch({ pace: PACES[kind] }))}
      {pace.kind === "one_video_leads" && row("leader", pace.leader, LEADER_OPTIONS,
        LEADER_HELP[pace.leader], PACES.one_video_leads.leader,
        (leader) => patch({ pace: LEADERS[leader] }))}
      {pace.kind === "one_video_leads" && pace.leader === "longest" && row("endsEarly", pace.ends_early,
        ENDS_EARLY_OPTIONS, "What its Frame shows until the others change too.", LEADERS.longest.ends_early,
        (ends_early) => patch({ pace: { ...pace, ends_early } }))}
    </section>
  );
}

/**
 * Timing: "Transition" (#40: Cross-fade or Fade out and in; owner 2026-10-15, "Let's make cross
 * fade an option") and "Fade between photos" (#41), its seconds. Central plans either; the fade
 * must leave 5 s of each photo free (authoring.js `sceneProblems`, Central's refusal).
 *
 * @param {RowsProps} props
 */
export function TimingRows({ value, patch, problems }) {
  const fade = Number(value.fadeSeconds ?? 0);
  const style = value.transitionStyle ?? D.transitionStyle;
  return (
    <>
      <FieldSlot problems={problems} field="transition">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.transition}
          help={TRANSITION_HELP[style]}
          defaultLabel={`Default: ${TRANSITION_LABELS[D.transitionStyle]}`}
          onReset={style === D.transitionStyle ? undefined : () => patch({ transitionStyle: D.transitionStyle })}
          state="idle"
          control={
            <SegmentedControl
              label={PLAYBACK_LABELS.transition}
              value={style}
              options={TRANSITION_OPTIONS}
              onChange={(next) => patch({ transitionStyle: next })}
            />
          }
        />
      </FieldSlot>
      <FieldSlot problems={problems} field="fade">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.fade}
          help="How long the change from one photo to the next takes. Off is a cut."
          defaultLabel={`Default: ${secondsWords(D.fadeSeconds)}`}
          onReset={fade === D.fadeSeconds ? undefined : () => patch({ fadeSeconds: D.fadeSeconds })}
          state="idle"
          error={reason(problems, "fade")}
          control={
            <Slider
              {...SETTING_RANGES.fadeSeconds}
              value={fade}
              unit="s"
              onCommit={(fadeSeconds) => {
                patch({ fadeSeconds });
                problems.touch("fade");
              }}
            />
          }
        />
      </FieldSlot>
    </>
  );
}

/**
 * Ending: "How it ends" (#62 the outro, #63 black or see-through) and, once it does more
 * than stop, its "Ending length". Reset of How it ends resets its length too.
 *
 * @param {RowsProps} props
 */
export function EndingRows({ value, patch, problems }) {
  const ending = value.ending ?? "none";
  const seconds = Number(value.endingSeconds ?? D.endingSeconds);
  const atDefault = ending === D.ending && seconds === D.endingSeconds;
  return (
    <section aria-label="Ending">
      <FieldSlot problems={problems} field="ending">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.ending}
          help={
            "When the Scene finishes: stop at once, cover its Frames with black, or the last " +
            "photo returns and fades out to what plays beneath."
          }
          defaultLabel={`Default: ${ENDING_LABELS[D.ending]}`}
          onReset={atDefault ? undefined : () => patch({ ending: D.ending, endingSeconds: D.endingSeconds })}
          state="idle"
          control={
            <SegmentedControl
              label={PLAYBACK_LABELS.ending}
              value={ending}
              options={ENDING_OPTIONS}
              onChange={(next) => patch({ ending: next })}
            />
          }
        />
      </FieldSlot>
      {ending !== "none" && (
        <FieldSlot problems={problems} field="endingSeconds">
          <SettingRow
            kind="content"
            label={PLAYBACK_LABELS.endingSeconds}
            defaultLabel={`Default: ${secondsWords(D.endingSeconds)}`}
            onReset={seconds === D.endingSeconds ? undefined : () => patch({ endingSeconds: D.endingSeconds })}
            state="idle"
            error={reason(problems, "endingSeconds")}
            control={
              <Slider
                {...SETTING_RANGES.endingSeconds}
                value={seconds}
                unit="s"
                onCommit={(endingSeconds) => {
                  patch({ endingSeconds });
                  problems.touch("endingSeconds");
                }}
              />
            }
          />
        </FieldSlot>
      )}
    </section>
  );
}

/**
 * Roadmap 5a's selection: "Order" (#43), "Don't repeat within" (#44; 0 is Off) and "Crop
 * limit" (the one row that replaced #48–#52). Don't repeat within only ranks: a Frame never
 * goes blank because of it. The crop limit is a fraction in the draft and whole percent on
 * its slider. A Scene without its own follows the house crop limit (`houseCropLimit`, Settings ›
 * Photo fit; follow-ups C1), and the row says so; moving the slider gives the Scene its own,
 * and Reset follows the house again. While the slider moves, `onCropPreview` gets each value
 * (the Fit board answers it by shape), and null once it is let go.
 *
 * @param {RowsProps & {houseCropLimit?: number|null, onCropPreview?: (limit: number|null) => void}} props
 */
export function SelectionRows({ value, patch, problems, houseCropLimit = null, onCropPreview }) {
  const order = value.order ?? D.order;
  const days = value.noRepeatDays ?? D.noRepeatDays;
  const typed = String(days).trim() !== "";
  const follows = value.cropLimit === null || value.cropLimit === undefined;
  // Following the house: the value is the served one (Settings › Photo fit), never a copy of
  // its default; until it is read the row draws no number.
  const known = !follows || houseCropLimit !== null;
  const crop = follows ? houseCropLimit : Number(value.cropLimit);
  const houseWords = houseCropLimit === null ? "the house setting" : `the house setting, ${cropWords(houseCropLimit)}`;
  const percents = {
    min: cropPercent(SETTING_RANGES.cropLimit.min),
    max: cropPercent(SETTING_RANGES.cropLimit.max),
    step: 1,
  };
  return (
    <>
      <FieldSlot problems={problems} field="order">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.order}
          help={
            "Shuffle gives every photo a turn, then shuffles again. On this day starts with " +
            "photos taken on today's date in earlier years."
          }
          defaultLabel={`Default: ${ORDER_LABELS[D.order]}`}
          onReset={order === D.order ? undefined : () => patch({ order: D.order })}
          state="idle"
          control={
            <SegmentedControl
              label={PLAYBACK_LABELS.order}
              value={order}
              options={ORDER_OPTIONS}
              onChange={(next) => patch({ order: next })}
            />
          }
        />
      </FieldSlot>
      <FieldSlot problems={problems} field="noRepeatDays">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.noRepeatDays}
          help="A photo shown recently waits its turn, but a Frame never goes blank because of it."
          defaultLabel={`Default: ${daysWords(D.noRepeatDays)}`}
          onReset={typed && Number(days) === D.noRepeatDays
            ? undefined
            : () => patch({ noRepeatDays: D.noRepeatDays })}
          state="idle"
          error={reason(problems, "noRepeatDays")}
          control={
            <Inline>
              <NumberInput
                {...SETTING_RANGES.noRepeatDays}
                value={days}
                onChange={(noRepeatDays) => {
                  patch({ noRepeatDays });
                  problems.touch("noRepeatDays");
                }}
              />
              <span aria-hidden="true">{typed && Number(days) === 0 ? "days: Off" : "days"}</span>
            </Inline>
          }
        />
      </FieldSlot>
      <FieldSlot problems={problems} field="cropLimit">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.cropLimit}
          help={
            "The most of a photo a Frame may cut away to fill itself. Faces and the " +
            "interesting part are always kept. " +
            (follows ? `This Scene follows ${houseWords}.` : "This Scene has its own.")
          }
          defaultLabel={`Default: follows ${houseWords}`}
          onReset={follows ? undefined : () => patch({ cropLimit: null })}
          state="idle"
          control={!known ? (
            <span className="text-sm text-muted" role="status">Reading the house setting…</span>
          ) : (
            <Slider
              {...percents}
              value={cropPercent(/** @type {number} */ (crop))}
              unit="%"
              onPreview={(percent) => onCropPreview?.(percent / 100)}
              onCommit={(percent) => {
                patch({ cropLimit: percent / 100 });
                onCropPreview?.(null);
              }}
            />
          )}
        />
      </FieldSlot>
    </>
  );
}

/**
 * Advanced: "Keep the last photo up" (#64) and "Keep these Frames together" (#65). An ending
 * is shown to the end, then what plays beneath: it keeps nothing after it (`after_end`,
 * authoring.js `buildSave`), so the kept photo never comes back and the two settings combine.
 *
 * @param {RowsProps} props
 */
export function AdvancedRows({ value, patch, problems }) {
  const keepLastPhoto = value.keepLastPhoto ?? D.keepLastPhoto;
  const keepTogether = value.keepTogether ?? D.keepTogether;
  return (
    <>
      <FieldSlot problems={problems} field="keepLastPhoto">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.keepLastPhoto}
          help={
            "When nothing new can play on a Frame, even after this Scene stops, it keeps " +
            "showing its last photo instead of going dark. An ending replaces it."
          }
          defaultLabel={`Default: ${onOff(D.keepLastPhoto)}`}
          onReset={keepLastPhoto === D.keepLastPhoto ? undefined : () => patch({ keepLastPhoto: D.keepLastPhoto })}
          state="idle"
          control={<Switch checked={keepLastPhoto} onChange={(checked) => patch({ keepLastPhoto: checked })} />}
        />
      </FieldSlot>
      <FieldSlot problems={problems} field="keepTogether">
        <SettingRow
          kind="content"
          label={PLAYBACK_LABELS.keepTogether}
          help={
            "While this Scene plays, other Scenes that need any of its Frames are turned away, " +
            "and it does not start while something more important covers them."
          }
          defaultLabel={`Default: ${onOff(D.keepTogether)}`}
          onReset={keepTogether === D.keepTogether ? undefined : () => patch({ keepTogether: D.keepTogether })}
          state="idle"
          control={<Switch checked={keepTogether} onChange={(checked) => patch({ keepTogether: checked })} />}
        />
      </FieldSlot>
    </>
  );
}
