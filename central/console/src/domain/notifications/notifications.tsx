import { useState } from "react";

import type { ChannelAdd, ChannelChange, ChannelView, NotificationSettings, NotificationsView, ProblemView } from "../../generated/contract";
import type { Severity } from "../../design/tokens";
import { EntityList } from "../../patterns/entity-list";
import { EmptyState } from "../../patterns/entity-page";
import { FactRow, Note } from "../../patterns/fact-row";
import { HealthBadge } from "../../patterns/health-badge";
import { SettingRow } from "../../patterns/setting-row";
import { Button } from "../../ui/button";
import { Dialog, DialogClose } from "../../ui/dialog";
import { Field, TextInput } from "../../ui/field";
import { Link } from "../../ui/link";
import { Section } from "../../ui/section";
import { SegmentedControl } from "../../ui/segmented-control";
import { Select } from "../../ui/select";
import { Inline, Stack } from "../../ui/stack";
import { Switch } from "../../ui/switch";
import {
  type ChannelKind, channelVerdict, DEFAULT_TELL_AFTER, KINDS, placeWords, problemHref, problemVerdict, tellAfterOptions, toldWords,
} from "./model";

/** What the page can do. Each answers null once done, or why it was not, in words; the page's next view
 * arrives through `view`. */
export interface NotificationActions {
  save: (settings: NotificationSettings) => Promise<string | null>;
  add: (channel: ChannelAdd) => Promise<string | null>;
  change: (id: string, channel: ChannelChange) => Promise<string | null>;
  remove: (id: string) => Promise<string | null>;
  test: (id: string) => Promise<string | null>;
}

export interface NotificationsProps {
  view: NotificationsView;
  /** Central's time in words. */
  since: (epochSeconds: number) => string;
  actions: NotificationActions;
}

function Channel({ channel, since, actions }: { channel: ChannelView; since: NotificationsProps["since"]; actions: NotificationActions }) {
  const [busy, setBusy] = useState<"test" | "change" | "remove" | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const act = async (what: "test" | "change" | "remove", request: () => Promise<string | null>) => {
    setBusy(what);
    setSaid(null);
    const problem = await request();
    setBusy(null);
    setSaid(problem);
    return problem;
  };
  return (
    <Section title={channel.name} heading="name" frame="nested" beside={<HealthBadge verdict={channelVerdict(channel, since)} />}>
      <Stack>
        <FactRow tone="set">{placeWords(channel)}</FactRow>
        <Inline>
          <Field label={`Tell ${channel.name}`}>
            <Switch checked={channel.enabled} disabled={busy !== null}
              onChange={(enabled) => void act("change", () => actions.change(channel.id, { name: channel.name, enabled, address: null }))} />
          </Field>
          <Button disabled={busy !== null} onClick={() => void act("test", () => actions.test(channel.id))}>
            {busy === "test" ? "Sending…" : "Send a test"}
          </Button>
          <Button variant="ghost" disabled={busy !== null} onClick={() => setAsking(true)}>Remove…</Button>
        </Inline>
        {said !== null && !asking && <Note live>{said}</Note>}
      </Stack>
      <Dialog open={asking} onOpenChange={setAsking} busy={busy === "remove"} title={`Remove ${channel.name}?`}
        actions={(
          <>
            <DialogClose variant="ghost">Keep it</DialogClose>
            <Button variant="danger" disabled={busy !== null}
              onClick={() => void act("remove", () => actions.remove(channel.id)).then((problem) => { if (problem === null) setAsking(false); })}>
              {busy === "remove" ? "Removing…" : "Remove"}
            </Button>
          </>
        )}>
        <Note>It is told nothing more. Photo Wall forgets its address, so adding it again needs the address again.</Note>
        {said !== null && <Note live>{said}</Note>}
      </Dialog>
    </Section>
  );
}

function AddChannel({ onAdd }: { onAdd: NotificationActions["add"] }) {
  const [kind, setKind] = useState<ChannelKind>("discord");
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const add = async () => {
    setBusy(true);
    const refused = await onAdd({ kind, name: name.trim() === "" ? KINDS[kind].name : name.trim(), address: address.trim() });
    setBusy(false);
    setProblem(refused);
    if (refused === null) {
      setName("");
      setAddress("");
    }
  };
  return (
    <Section title="Add a place" heading="name" frame="nested">
      <Stack>
        <Field label="Kind">
          <SegmentedControl label="Kind" value={kind} onChange={(next) => { setKind(next); setProblem(null); }}
            options={(Object.keys(KINDS) as ChannelKind[]).map((each) => ({ value: each, label: KINDS[each].name }))} />
        </Field>
        <Field label="Name" help="What this page calls it.">
          <TextInput value={name} placeholder={KINDS[kind].name} onChange={setName} disabled={busy} />
        </Field>
        <Field label={KINDS[kind].address} help={`${KINDS[kind].help} It is kept by Central and never shown again.`}
          error={problem === null ? undefined : `Not added: ${problem}`}>
          <TextInput type="password" width="long" value={address} disabled={busy}
            onChange={(next) => { setAddress(next); setProblem(null); }} />
        </Field>
        <Inline>
          <Button variant="primary" disabled={busy || address.trim() === ""} onClick={() => void add()}>{busy ? "Adding…" : "Add"}</Button>
        </Inline>
      </Stack>
    </Section>
  );
}

type Setting = keyof NotificationSettings;

function When({ settings, onSave }: { settings: NotificationSettings; onSave: NotificationActions["save"] }) {
  const [saving, setSaving] = useState<{ setting: Setting; state: "saving" | "saved" | "error"; error?: string; draft?: NotificationSettings } | null>(null);
  const shown = saving?.state === "saving" && saving.draft !== undefined ? saving.draft : settings;
  const save = async (setting: Setting, patch: Partial<NotificationSettings>) => {
    const draft = { ...settings, ...patch };
    setSaving({ setting, state: "saving", draft });
    const problem = await onSave(draft);
    setSaving(problem === null ? { setting, state: "saved" } : { setting, state: "error", error: problem });
  };
  const stateOf = (setting: Setting) => (saving?.setting === setting ? saving.state : "idle");
  const errorOf = (setting: Setting) => (saving?.setting === setting ? saving.error : undefined);
  const busy = saving?.state === "saving";
  return (
    <Section title="When to be told">
      <SettingRow kind="house" label="After it has been wrong for" state={stateOf("tell_after_minutes")} error={errorOf("tell_after_minutes")}
        help="What puts itself right sooner is never told." defaultLabel="Default: 15 minutes"
        onReset={settings.tell_after_minutes === DEFAULT_TELL_AFTER ? undefined
          : () => void save("tell_after_minutes", { tell_after_minutes: DEFAULT_TELL_AFTER })}
        control={<Select value={String(shown.tell_after_minutes)} options={tellAfterOptions(shown.tell_after_minutes)} disabled={busy}
          onChange={(minutes) => void save("tell_after_minutes", { tell_after_minutes: Number(minutes) })} />} />
      <SettingRow kind="house" label="Quiet during Night off" state={stateOf("quiet_during_night_off")} error={errorOf("quiet_during_night_off")}
        help="A message waits until the house's Night off ends." defaultLabel="Default: on"
        control={<Switch checked={shown.quiet_during_night_off} disabled={busy}
          onChange={(quiet) => void save("quiet_during_night_off", { quiet_during_night_off: quiet })} />} />
      <SettingRow kind="house" label="Say when it is over" state={stateOf("tell_when_over")} error={errorOf("tell_when_over")}
        help="One more message once it has been right for 30 minutes." defaultLabel="Default: on"
        control={<Switch checked={shown.tell_when_over} disabled={busy}
          onChange={(over) => void save("tell_when_over", { tell_when_over: over })} />} />
    </Section>
  );
}

type ProblemRow = ProblemView & { key: string; severity: Severity };

/** The problems as a list: what still is wrong, then what is over, each with whether anyone was told. */
function Problems({ view, since }: { view: NotificationsView; since: NotificationsProps["since"] }) {
  const rows = view.problems.map((problem): ProblemRow => ({ ...problem, key: problem.id, severity: problemVerdict(problem, since).severity }));
  return (
    <EntityList<ProblemRow>
      label="What needed someone"
      columns={[
        { id: "what", header: "What", rowHeader: true, cell: (row) => (
          <>
            <Link href={problemHref(row)}>{row.title}</Link>
            {row.ended_at === null && <Note>{row.text}</Note>}
          </>
        ) },
        { id: "state", header: "State", cell: (row) => <HealthBadge verdict={problemVerdict(row, since)} /> },
        { id: "told", header: "Told", cell: (row) => toldWords(row, view.settings, view.channels, since) },
      ]}
      groups={[
        { title: "Not over", rows: rows.filter((row) => row.ended_at === null) },
        { title: "Over", rows: rows.filter((row) => row.ended_at !== null) },
      ]}
      empty="Nothing in the last 90 days."
    />
  );
}

/**
 * Settings › Notifications (decision 0050, G9): where a person is told that something stays wrong, when,
 * and what has needed one lately. A channel's address is typed once and never comes back: the page shows
 * its host. Each setting saves as it is changed.
 */
export function Notifications({ view, since, actions }: NotificationsProps) {
  return (
    <Stack>
      <Note>Photo Wall tells you when something stays wrong and does not put itself right: a Frame with no picture, a Node that is offline or too hot, a display that does not answer, or a job in Central that keeps failing.</Note>
      <Section title="Where to be told">
        <Stack>
          {view.channels.length === 0 && <EmptyState>Choose where to be told. Until then this page is the only place that says.</EmptyState>}
          {view.channels.map((channel) => <Channel key={channel.id} channel={channel} since={since} actions={actions} />)}
          <AddChannel onAdd={actions.add} />
        </Stack>
      </Section>
      <When settings={view.settings} onSave={actions.save} />
      <Problems view={view} since={since} />
    </Stack>
  );
}
