import { useCallback, useEffect, useRef, useState } from "react";

import { EmptyState } from "../patterns/entity-page";
import { FactGroup, FactRow, Note } from "../patterns/fact-row";
import { OwnerLinks } from "../patterns/link-to-owner";
import { ProblemCard } from "../patterns/problem-card";
import { SettingRow } from "../patterns/setting-row";
import { usePolledRead } from "../polledRead.js";
import { endPowerTest, readFramePower, requestPowerTest, savePowerSettings } from "../powerApi.js";
import { POWER, power as powerWords } from "../powerWords.js";
import type { HeardEntityView } from "../generated/contract";
import { formatRoute } from "../routes.js";
import { Button } from "../ui/button";
import { Select } from "../ui/select";
import { Section } from "../ui/section";
import { Inline } from "../ui/stack";
import { Switch } from "../ui/switch";
import { FrameWhy, type WhyRead } from "./frame-why";
import { readHomeAssistant } from "./home-assistant/api";
import { entityLabel } from "./room-lights/model";

/** How the Node turns a display off and on (contracts/node_output.py `PowerMethod`). */
export type PowerMethod = "hdmi-cec" | "ddc-ci" | "signal-off" | "external-controller";
/** What one power attempt established (contracts/node_output.py `PowerResult`). */
export type PowerResult = "confirmed" | "signal-stopped" | "did-not-answer" | "not-supported" | "another-input";
type Power = "on" | "off";

/** A Display's power settings (central/displays/views.py `DisplayPowerSettings`); null = best detected. */
export interface PowerSettings {
  power_method: PowerMethod | null;
  switch_input_on_power_on: boolean;
  never_off_on_other_input: boolean;
  /** The Home Assistant switch that is this display's, used with external-controller (decision 0065). */
  power_switch: string | null;
}

/** GET /v1/operator/frames/{frame_id}/power (central/displays/views.py `FramePowerView`). */
export interface FramePowerView extends PowerSettings {
  frame_id: string;
  status: "unbound" | "idle" | "waiting" | "answered";
  device_id: string | null;
  output_id: string | null;
  display_id: string | null;
  answers: PowerMethod[];
  method_in_use: PowerMethod | null;
  /** What the external controller last told the Node; null: the Node's release has none. */
  external: { reads: Power | null; waiting: "no-switch-chosen" | "switch-offline" | null } | null;
  test: { request_id: string; power: Power; for_seconds: number; ends_at: number } | null;
  result: PowerResult | null;
  in_force: InForceView | null;
  linked: boolean | null;
  last_heard_at: number | null;
}

/**
 * What the Node says it carries out (central/displays/views.py InForceView): the console test, the
 * power timetable at the Node's clock (`since`: the set time in force, house time), or nothing when
 * the timetable ran out (a week without Central: the display is left as it is).
 */
export interface InForceView {
  kind: "test" | "timetable" | "timetable-ran-out";
  power: Power | null;
  request_id: string | null;
  remaining_seconds: number | null;
  since: string | null;
}

/** A save in flight or done, per setting row. */
export type SaveState = { label: string; state: "saving" | "saved" | "error"; error?: string } | null;

/** How often the tab re-reads, and how often while it waits for the Node to answer a test. */
const CADENCE_MS = 10000;
const WAITING_CADENCE_MS = 2000;
const BEST = "best-detected";
const WAITING = "Waiting for the Frame";

const EXTERNAL: PowerMethod = "external-controller";
const METHOD_WORDS: Record<PowerMethod, string> = {
  "hdmi-cec": "HDMI-CEC",
  "ddc-ci": "DDC/CI",
  "signal-off": "HDMI signal off (the display may sleep)",
  "external-controller": POWER.externalController,
};
/** The methods offered: an external controller only where the Node has one, or while it is the one chosen. */
const methodOptions = (external: boolean) => [
  { value: BEST, label: "Best detected" },
  ...(Object.keys(METHOD_WORDS) as PowerMethod[]).filter((value) => external || value !== EXTERNAL)
    .map((value) => ({ value, label: METHOD_WORDS[value] })),
];
export const DEFAULT_SETTINGS: PowerSettings = {
  power_method: null, switch_input_on_power_on: true, never_off_on_other_input: true, power_switch: null,
};

const RESULT_WORDS: Record<Exclude<PowerResult, "confirmed" | "not-supported" | "signal-stopped">, string> = {
  "did-not-answer": POWER.didNotAnswer,
  "another-input": "Left on: the display is showing another input",
};
/** Signal off stops or restarts the Node's own picture: nothing is claimed about the display. */
const SIGNAL_WORDS: Record<Power, string> = {
  off: "Picture stopped; the display may sleep",
  on: "Picture back on",
};

/** One result in words for a request of `power`; null when there is nothing to claim. An external controller's is
 * its switch's word, never the display's. */
function resultWords(power: Power, result: PowerResult, method: PowerMethod | null): string | null {
  if (method === EXTERNAL && result === "confirmed") return powerWords("externalConfirmed", { power });
  if (method === EXTERNAL && result === "did-not-answer") return powerWords("externalDidNotFollow", { power });
  if (result === "confirmed") return `Display confirmed ${power}`;
  if (result === "not-supported") return null;
  if (result === "signal-stopped") return SIGNAL_WORDS[power];
  return RESULT_WORDS[result];
}

/**
 * What the tab says about the latest test, or null when it has nothing to say. `sent` is the test
 * this page sent last, until a read names it: a read that does not is older than the send, so the
 * tab waits rather than show the previous test's answer. A result shows only once Central says the
 * Node's report answers the document change carrying the test (`status` answered). `turnedOn`: this
 * page pressed Turn on, which ended the test (owner q1, 2026-10-10: the request underneath takes
 * over); the tab waits until no test is live and Central has the Node's result for the request now in
 * force (`result`, central/displays/model.py `power_result`), then says it.
 */
export function testWords(view: FramePowerView, sent: string | null, turnedOn = false): string | null {
  if (sent !== null && view.test?.request_id !== sent) return WAITING;
  if (turnedOn) {
    if (view.test !== null || view.result === null || view.in_force === null) return WAITING;
    return view.in_force.power === null ? null : resultWords(view.in_force.power, view.result, view.method_in_use);
  }
  if (view.status === "waiting") return WAITING;
  if (view.status !== "answered" || view.test === null || view.result === null) return null;
  return resultWords(view.test.power, view.result, view.method_in_use);
}

/** What stands in the way of the external controller, or happened at its switch since; null: nothing. */
export function externalWords(view: FramePowerView, settings: PowerSettings): string | null {
  if (view.external === null) return POWER.externalNotOnNode;
  if (settings.power_switch === null) return POWER.externalChoose;
  const { reads, waiting } = view.external;
  if (waiting === "switch-offline") return POWER.externalUnavailable;
  const wanted = view.in_force?.power ?? null;
  return view.method_in_use === EXTERNAL && view.status !== "waiting" && view.result === "confirmed"
    && reads !== null && wanted !== null && reads !== wanted
    ? powerWords("externalChangedSince", { power: reads }) : null;
}

/** The Home Assistant switch that is this display's, one of those Central last heard (the saved one stays a choice
 * while it is not heard), and what it reads. */
function ExternalSwitch({ view, settings, heard, saving, onSettings }: {
  view: FramePowerView; settings: PowerSettings; heard: readonly HeardEntityView[] | null; saving: SaveState;
  onSettings: (next: PowerSettings, label: string) => void;
}) {
  const label = POWER.externalSwitch;
  const state = rowState(saving, label);
  const saved = settings.power_switch;
  const switches = (heard ?? []).filter((each) => each.entity.startsWith("switch."));
  const options = [
    ...switches.map((each) => ({ value: each.entity, label: entityLabel(each) })).sort((a, b) => a.label.localeCompare(b.label)),
    ...(saved !== null && !switches.some((each) => each.entity === saved) ? [{ value: saved, label: saved }] : []),
  ];
  const words = externalWords(view, settings);
  const reads = view.external?.reads ?? null;
  return (
    <>
      {heard !== null && options.length === 0 ? <Note>{POWER.externalNoSwitches}</Note> : (
        <SettingRow
          kind="equipment" belongsTo="display" actsOn="display-hardware" label={label} help={POWER.externalSwitchHelp}
          state={state.state} error={state.error}
          control={<Select value={saved} options={options} width="fit"
            onChange={(next) => onSettings({ ...settings, power_switch: next }, label)} />}
        />
      )}
      {reads !== null && <FactRow label={POWER.externalReads} tone="reported">{reads === "on" ? "On" : "Off"}</FactRow>}
      {words !== null && <Note>{words}</Note>}
    </>
  );
}

export interface PowerPanelProps {
  view: FramePowerView;
  /** The settings shown: the saved ones, or a change being saved. */
  settings: PowerSettings;
  saving: SaveState;
  /** Home Assistant's entities as Central last heard them; null: not read (they are, with an external controller). */
  heard?: readonly HeardEntityView[] | null;
  /** The test this page sent last, until a read names it. */
  sent: string | null;
  /** This page pressed Turn on since its last Test: turn off. */
  turnedOn?: boolean;
  /** A test is being sent: both buttons wait. */
  sending: boolean;
  hardwareHref: string;
  /** "off": Test: turn off. "on": Turn on, which ends the test (it starts no test of its own). */
  onTest: (power: Power) => void;
  onSettings: (next: PowerSettings, label: string) => void;
}

/** One SettingRow's save state, from the panel's one save in flight. */
function rowState(saving: SaveState, label: string): { state: "idle" | "saving" | "saved" | "error"; error?: string } {
  return saving?.label === label ? saving : { state: "idle" };
}

/** The display's input setting (#117): the one control the Power and Picture tabs share. */
export const INPUT_LABEL = "Switch the display to this input on power-on";

/**
 * The display's input setting (#117) as one SettingRow, saved on change with the display's other
 * power settings (one stored setting, one route: PUT …/power-settings). The Power tab and the
 * Picture tab both show this row (owner, 2026-10-12: "Let’s put it on both. That seems like the
 * optimal UX"; decision 0022 R10).
 */
export function InputSettingRow({ settings, saving, onSettings }: {
  settings: PowerSettings; saving: SaveState; onSettings: (next: PowerSettings, label: string) => void;
}) {
  const state = rowState(saving, INPUT_LABEL);
  const change = (on: boolean) => onSettings({ ...settings, switch_input_on_power_on: on }, INPUT_LABEL);
  return (
    <SettingRow
      kind="equipment" belongsTo="display" actsOn="display-hardware" label={INPUT_LABEL}
      defaultLabel="Default: On"
      onReset={settings.switch_input_on_power_on ? undefined : () => change(true)}
      state={state.state} error={state.error}
      control={<Switch checked={settings.switch_input_on_power_on} onChange={change} />}
    />
  );
}

/**
 * The Power tab's content for one read (design-language §8 row B6; console design §5 Power):
 * the power method and its two switches, saved on change, then Test: turn off and Turn on with
 * what the Node answered. Turn on only ends a test, so it waits while none is live or sent.
 */
export function PowerPanel({
  view, settings, saving, heard = null, sent, turnedOn = false, sending, hardwareHref, onTest, onSettings,
}: PowerPanelProps) {
  if (view.status === "unbound") {
    return (
      <>
        <EmptyState>Choose which Node and HDMI port feeds this Frame</EmptyState>
        <OwnerLinks links={[{ text: "Choose on the Hardware tab", href: hardwareHref }]} />
      </>
    );
  }
  const words = testWords(view, sent, turnedOn);
  const change = (patch: Partial<PowerSettings>, label: string) => onSettings({ ...settings, ...patch }, label);
  const method = "Power method";
  const other = "Never power off while the display shows another input";
  const methodState = rowState(saving, method);
  const otherState = rowState(saving, other);
  return (
    <>
      {view.display_id === null ? (
        <Note>No display has been seen for this Frame yet. Its power settings appear once one is.</Note>
      ) : (
        <>
          <SettingRow
            kind="equipment" belongsTo="display" actsOn="display-hardware" label={method}
            help="How this display is turned off and on. These settings belong to the display and move with it."
            defaultLabel="Default: Best detected"
            onReset={settings.power_method === null ? undefined : () => change({ power_method: null }, method)}
            state={methodState.state} error={methodState.error}
            control={(
              <Select
                value={settings.power_method ?? BEST}
                options={methodOptions(view.external !== null || settings.power_method === EXTERNAL)}
                onChange={(next) => change({ power_method: next === BEST ? null : next as PowerMethod }, method)}
              />
            )}
          />
          {settings.power_method === EXTERNAL && (
            <ExternalSwitch view={view} settings={settings} heard={heard} saving={saving} onSettings={onSettings} />
          )}
          <InputSettingRow settings={settings} saving={saving} onSettings={onSettings} />
          <SettingRow
            kind="equipment" belongsTo="display" actsOn="display-hardware" label={other}
            help="Someone may be watching something else on it. When the display can't say which input it shows, the off goes ahead."
            defaultLabel="Default: On"
            onReset={settings.never_off_on_other_input ? undefined : () => change({ never_off_on_other_input: true }, other)}
            state={otherState.state} error={otherState.error}
            control={<Switch checked={settings.never_off_on_other_input}
              onChange={(next) => change({ never_off_on_other_input: next }, other)} />}
          />
        </>
      )}
      {view.answers.length > 0 && (
        <FactRow label="Answered when asked" tone="reported">
          {view.answers.map((answer) => METHOD_WORDS[answer]).join(", ")}
        </FactRow>
      )}
      {view.method_in_use !== null && <FactRow label="In use" tone="reported">{METHOD_WORDS[view.method_in_use]}</FactRow>}
      <FactGroup title="Test">
        <Note>Test: turn off turns the display off for 5 min, or until you press Turn on.</Note>
        <Inline>
          <Button disabled={sending} onClick={() => onTest("off")}>Test: turn off</Button>
          <Button disabled={sending || (view.test === null && sent === null)} onClick={() => onTest("on")}>Turn on</Button>
        </Inline>
        {words !== null && <Note live>{words}</Note>}
        {view.status === "answered" && view.result === "not-supported" && sent === null && (
          <EmptyState>
            No way to turn this display off answered. If a switch in Home Assistant turns it off,
            choose {POWER.externalController} above.
          </EmptyState>
        )}
      </FactGroup>
    </>
  );
}

const settingsOf = (view: FramePowerView): PowerSettings => ({
  power_method: view.power_method,
  switch_input_on_power_on: view.switch_input_on_power_on,
  never_off_on_other_input: view.never_off_on_other_input,
  power_switch: view.power_switch,
});
const sameSettings = (a: PowerSettings, b: PowerSettings) => a.power_method === b.power_method
  && a.switch_input_on_power_on === b.switch_input_on_power_on && a.never_off_on_other_input === b.never_off_on_other_input
  && a.power_switch === b.power_switch;

type Read = { ok: true; view: FramePowerView } | { ok: false; error: string } | null;

/**
 * A display's power settings as a tab shows and saves them, from the tab's own read of GET …/power
 * (`refresh` re-reads it): the saved ones, or a change being saved, shown at once and until a read
 * carries it. Saves go one at a time, in the order they were made: each sends every setting, so one arriving late
 * would take back the next (a method chosen, then its switch). Both tabs that show the input row save through this, so the rule has one home.
 */
export function usePowerSettingsSave(view: FramePowerView | null, refresh: () => Promise<void>) {
  const [edited, setEdited] = useState<PowerSettings | null>(null);
  const [saving, setSaving] = useState<SaveState>(null);
  const before = useRef<Promise<unknown>>(Promise.resolve());
  useEffect(() => {
    if (view !== null && edited !== null && sameSettings(edited, settingsOf(view))) setEdited(null);
  }, [view, edited]);
  const save = async (next: PowerSettings, label: string) => {
    if (view?.display_id == null) return;
    setEdited(next);
    setSaving({ label, state: "saving" });
    const displayId = view.display_id;
    const sending = before.current.then(() => savePowerSettings(displayId, next));
    before.current = sending;
    const result = await sending as { ok: true } | { ok: false; error: string };
    if (before.current !== sending) return;       // a later save speaks for this one
    if (result.ok) {
      setSaving({ label, state: "saved" });
    } else {
      setEdited(null);
      setSaving({ label, state: "error", error: result.error === "unreachable"
        ? "Photo Wall's server did not answer." : `Photo Wall's answer: ${result.error}` });
    }
    void refresh();
  };
  return { settings: view === null ? null : edited ?? settingsOf(view), saving, save };
}

/**
 * The Frame page's Power tab (roadmap 1b, slice K2): read from GET …/power while it is shown (more
 * often while a test waits for the Node), the display's power settings saved on change, and the two
 * test buttons. A changed setting shows at once and stays shown until a read carries it. Its first
 * line is the Frame's one power line, from Why (the Overview's; the page reads it once): what
 * the display should be and what the Node carries out, a test included, are that one line.
 */
export function FramePower({ frameId, why, readAt = null }: { frameId: string; why: WhyRead; readAt?: number | null }) {
  const [sent, setSent] = useState<string | null>(null);
  const [turnedOn, setTurnedOn] = useState(false);
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [waiting, setWaiting] = useState(false);

  const load = useCallback(async () => (await readFramePower(frameId)) as Read, [frameId]);
  const { value: read, refresh } = usePolledRead(load, {
    cadenceMs: waiting ? WAITING_CADENCE_MS : CADENCE_MS, initial: null as Read,
  });
  const view = read?.ok ? read.view : null;
  const { settings, saving, save } = usePowerSettingsSave(view, refresh);

  const external = settings?.power_method === EXTERNAL;
  const { value: house } = usePolledRead(readHomeAssistant, {
    cadenceMs: CADENCE_MS, skip: !external, initial: null as Awaited<ReturnType<typeof readHomeAssistant>> | null,
  });

  useEffect(() => {
    if (view === null) return;
    if (sent !== null && view.test?.request_id === sent) setSent(null);
    setWaiting(testWords(view, sent, turnedOn) === WAITING);
  }, [view, sent, turnedOn]);

  const test = async (power: Power) => {
    if (sending) return;
    setSending(true);
    setProblem(null);
    type Answer = { ok: true; accepted?: { request_id: string } } | { ok: false; error: string };
    const result = (power === "off" ? await requestPowerTest(frameId) : await endPowerTest(frameId)) as Answer;
    if (result.ok) {
      setSent(result.accepted?.request_id ?? null);
      setTurnedOn(power === "on");
      setWaiting(true);
    } else {
      setProblem(result.error);
    }
    setSending(false);
    void refresh();
  };

  let body;
  if (read === null) {
    body = <Note>Reading the display's power…</Note>;
  } else if (!read.ok) {
    body = (
      <ProblemCard
        scope="central"
        variant="inline"
        verdict={{ severity: "unknown", label: "Can't tell", receipt: null }}
        what="Photo Wall's server did not answer with this Frame's power."
        doing="The page tries again by itself."
        details={<Note>{`Photo Wall's answer: ${read.error}`}</Note>}
      />
    );
  } else {
    body = (
      <PowerPanel
        view={read.view}
        settings={settings ?? settingsOf(read.view)}
        saving={saving}
        heard={house?.ok ? house.view.entities : null}
        sent={sent}
        turnedOn={turnedOn}
        sending={sending}
        hardwareHref={formatRoute({ section: "wall", id: frameId, tab: "hardware" })}
        onTest={(power) => { void test(power); }}
        onSettings={(next, label) => { void save(next, label); }}
      />
    );
  }
  return (
    <Section title="Power">
      <FrameWhy read={why} readAt={readAt} powerOnly />
      {body}
      {problem !== null && (
        <ProblemCard
          scope="setup"
          variant="inline"
          live
          verdict={{ severity: "todo", label: "Not sent", receipt: null }}
          what="This was not sent. Try it again."
          doing={null}
          details={<Note>{`Photo Wall's answer: ${problem}`}</Note>}
        />
      )}
    </Section>
  );
}

/**
 * The Picture tab's input setting (decision 0022 R10): the Power tab's own row (InputSettingRow),
 * read from the same GET …/power and saved through the same route, so a change on either tab shows
 * on the other. Shown once the Node has reported a display on this Frame's HDMI port; the picture
 * editor above already says why there is none.
 */
export function FrameInput({ frameId }: { frameId: string }) {
  const load = useCallback(async () => (await readFramePower(frameId)) as Read, [frameId]);
  const { value: read, refresh } = usePolledRead(load, { cadenceMs: CADENCE_MS, initial: null as Read });
  const view = read?.ok ? read.view : null;
  const { settings, saving, save } = usePowerSettingsSave(view, refresh);
  if (view === null || view.display_id === null || settings === null) return null;
  return (
    <Section title="Input">
      <InputSettingRow settings={settings} saving={saving} onSettings={(next, label) => { void save(next, label); }} />
    </Section>
  );
}
