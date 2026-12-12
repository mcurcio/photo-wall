/**
 * A Frame's status in words (decision 0036; design language §6): the ONE place the console words
 * Central's codes, maps each status word to its severity and builds the chip. Central composes the
 * status (central/frame_status/) and sends codes; nothing here, and nothing else in the console,
 * works a status word out. A Frame view says whether the Frame is available and since when; why not is
 * said by the layer Find the cause leads to (domain/find-the-cause.tsx), never here. Every vocabulary below is an exhaustive `Record` over the generated
 * union, so a code Central adds and this module does not word fails the typecheck.
 *
 * Pure, with no markup: components only render what it says. It runs under Node as it is (a test
 * imports it), so it holds only erasable TypeScript and names its imports' files.
 */
import type { Severity } from "../design/tokens.ts";
import { CONSTANTS } from "../generated/contract.ts";
import type {
  Action, Because, CausePlace, FramePlace, FrameStatus, HomeView, HouseProblemCode, HouseStatus, NowNext, Override, OverrideKind, Playing,
  Problem, ProgressStep, SetupStep, StatusWord,
} from "../generated/contract.ts";
import type { Verdict } from "../patterns/health-badge.tsx";
import { formatRoute } from "../routes.js";
import { instantWords } from "../timeWords.js";

// --- The six words, their severity and their order (design language §6).

/** The six status words, as the console says them. */
export const STATUS_WORDS: Record<StatusWord, string> = {
  "not-showing": "Not showing",
  "cant-tell": "Can't tell",
  "needs-a-look": "Needs a look",
  "getting-ready": "Getting ready",
  showing: "Showing",
  resting: "Resting",
};

/** Each word's severity on the design system's one scale. */
export const STATUS_SEVERITY: Record<StatusWord, Severity> = {
  "not-showing": "alarm",
  "cant-tell": "unknown",
  "needs-a-look": "notice",
  "getting-ready": "notice",
  showing: "ok",
  resting: "ok",
};

/** The words worst first (Central's order; said here for the counts). */
export const WORST_FIRST: readonly StatusWord[] = ["not-showing", "cant-tell", "needs-a-look", "getting-ready", "showing", "resting"];

/** The house word: the worst Frame word, or All good. */
export const HOUSE_WORDS: Record<HouseStatus["word"], string> = { ...STATUS_WORDS, "all-good": "All good" };

/** Setup is not status: a Frame still in setup says its step on a `todo` chip. */
export const SETUP_WORDS: Record<SetupStep, string> = {
  "needs-a-pi": "Needs a Node",
  "display-changed": "Display changed",
  "check-position": "Check its Position",
};

/** What a Frame in setup waits for, in one line. */
const SETUP_LINES: Record<SetupStep, string> = {
  "needs-a-pi": "Choose its Node and HDMI port",
  "display-changed": "Another display is on its HDMI port: confirm it",
  "check-position": "Check where the picture sits on its display",
};

// --- The house's own problems.

/** A house trouble in one sentence: Home's card. */
export const HOUSE_PROBLEM_LINES: Record<HouseProblemCode, string> = {
  "hub-unreachable": "Central can't reach any Node: the part of Central that talks to the Nodes is not answering.",
  "worker-stopped": "Central can't reach any Node: Central's background service has stopped.",
  "scheduler-failing": "Central is not keeping the show up to date: one of its regular jobs keeps failing.",
  "planning-issue": "Central could not work out part of what to show next.",
  "source-trouble": "A Photo source a Scene uses could not be read.",
  "no-library-answers": "No photo library is answering. The Frames keep playing the photos they have.",
};

/** The word a house trouble speaks for the house: Central's own rule (policy.py `HOUSE_PROBLEM_WORDS`). */
const HOUSE_PROBLEM_WORD: Record<HouseProblemCode, StatusWord> = {
  "hub-unreachable": "cant-tell",
  "worker-stopped": "cant-tell",
  "scheduler-failing": "needs-a-look",
  "planning-issue": "needs-a-look",
  "source-trouble": "needs-a-look",
  "no-library-answers": "needs-a-look",
};

// --- What is said about one status.

/** What a Frame that is Getting ready waits on, in one line. */
const PROGRESS_WORDS: Record<ProgressStep, string> = {
  "install-restarting": "Restarting on a new version",
  rebooting: "Restarting",
  starting: "Starting",
  "waiting-to-start": "Waiting for its start time",
  "preparing-photos": "Preparing photos",
};

/** Why a display is off on purpose, as Resting says it. */
const POWER_WORDS: Record<NonNullable<Because["power"]>, string> = {
  "night-off": "Night off",
  hold: "Held off",
  test: "Off for a test",
  "on-underneath": "On",
};

/** A Frame that is dark because nothing is to play on it now (no Scene targets it, or its Scene blacks it). */
const NOTHING_TO_SHOW = "Nothing to show right now";

// --- The everyday actions a Frame offers (decision 0036, slice 3).

/** What may be asked of a Frame from its menu (decision 0036's labels). Pause's length is
 * Central's default (setting #86, `PAUSE_SECONDS`). Every one is asked of Central; a Frame view
 * offers no fix (decision 0038: the fix is on the page Find the cause opens). */
export const ACTION_WORDS: Record<Action, string> = {
  skip: "Skip this Frame",
  previous: "Previous on this Frame",
  "never-show": "Never show this photo",
  pause: `Pause for ${CONSTANTS.PAUSE_SECONDS === 3600 ? "1 hour" : `${Math.round(CONSTANTS.PAUSE_SECONDS / 60)} minutes`}`,
};

/** The actions a Frame's menu lists, in its order (decision 0036, "The console"). */
export const ACTION_ORDER: readonly Action[] = ["skip", "previous", "pause", "never-show"];

/** An everyday action, asked of Central (decision 0036, slice 3): every action a Frame offers. */
export type EverydayAction = Action;

/** The actions a Frame's menu offers now, in its order: only what Central's `can` holds (an
 * action not offered is absent, never disabled). */
export function offeredActions(status: FrameStatus | null | undefined): Action[] {
  const can = status?.can ?? [];
  return ACTION_ORDER.filter((action) => can.includes(action));
}

/** Each kind of override: its banner's name, and its way back. */
export const OVERRIDE_WORDS: Record<OverrideKind, { label: string; back: string }> = {
  "power-hold": { label: "Holds", back: "Resume schedule" },
  takeover: { label: "Show now", back: "Back to normal" },
  pause: { label: "Paused", back: "Carry on" },
};

/** What plays, by the kind of request that wins. */
const PLAYING_WORDS: Record<Playing["kind"], (name: string) => string> = {
  program: (name) => name,
  "show-now": (name) => `Show now: ${name}`,
  "default-scene": (name) => `Default Scene: ${name}`,
};

// --- The chip and the verdict.

declare const STATUS_VERDICT: unique symbol;

/**
 * A Frame's or the house's status as a `Verdict`, branded: only this module makes one, so a
 * component that shows live Frame health cannot pass words of its own (design language §6).
 */
export type StatusVerdict = Verdict & { readonly [STATUS_VERDICT]: true };

/** How a status is drawn on the one chip: the severity and the words. */
export interface FrameChip {
  severity: Severity;
  label: string;
}

const verdict = (severity: Severity, label: string) => ({ severity, label, receipt: null }) as StatusVerdict;

/** What is said of a Frame whose status Central has not served (no read yet, or the read failed):
 * nobody reported, so nothing is guessed (P4). */
const NOT_SERVED = verdict("unknown", STATUS_WORDS["cant-tell"]);

/**
 * A Frame's status as a verdict: its word on its severity, or its setup step as a `todo`; null
 * (not served) is Can't tell.
 */
export function statusVerdict(status: FrameStatus | null | undefined): StatusVerdict {
  if (status == null) return NOT_SERVED;
  if (status.word !== null) return verdict(STATUS_SEVERITY[status.word], STATUS_WORDS[status.word]);
  return verdict("todo", status.setup === null ? "Not set up" : SETUP_WORDS[status.setup]);
}

/** A Frame's status as the one chip, drawn the same way everywhere. */
export function frameChip(status: FrameStatus | null | undefined): FrameChip {
  const { severity, label } = statusVerdict(status);
  return { severity, label };
}

/** The house word as a verdict; null (not served) is Can't tell. */
export function houseVerdict(house: HouseStatus | null | undefined): StatusVerdict {
  if (house == null) return NOT_SERVED;
  return verdict(house.word === "all-good" ? "ok" : STATUS_SEVERITY[house.word], HOUSE_WORDS[house.word]);
}

// --- Reading Home's document.

/** What the console's snapshot holds of Home's read (useSnapshot.js): the last document read. */
export interface HomeHeld {
  home?: HomeView | null;
  /** Central's time of the snapshot read. */
  readAt?: number;
  /** The newest read of Home's document failed: what is held is the last one that answered. */
  homeFailed?: boolean;
  /** Central's time of the last read of Home's document that answered. */
  homeReadAt?: number | null;
}

/** Central's time of the last read that answered, when the newest one did not (`refreshFailed`: the
 * snapshot's own); null: what is held is current. */
export function staleSince(snapshot: HomeHeld | null | undefined, refreshFailed: boolean): number | null {
  if (refreshFailed) return snapshot?.readAt ?? null;
  return snapshot?.homeFailed === true ? snapshot.homeReadAt ?? null : null;
}

/** Every Frame's place on its wall, across the walls. */
export function framePlaces(home: HomeView | null | undefined): FramePlace[] {
  return (home?.walls ?? []).flatMap((wall) => wall.frames);
}

/** One Frame's served status, or null: Home is not read, or does not list the Frame. */
export function statusOf(home: HomeView | null | undefined, frameId: string): FrameStatus | null {
  return framePlaces(home).find((place) => place.frame_id === frameId)?.status ?? null;
}

/** One Frame's served status from the console's snapshot (the legacy modules' way in). */
export function frameStatusIn(snapshot: HomeHeld | null | undefined, frameId: string): FrameStatus | null {
  return statusOf(snapshot?.home, frameId);
}

/**
 * What may be asked of the Frame from the snapshot: its status's `can` while Home's document is
 * current, none from one that is not (decision 0036: an action is never offered from a document
 * that is not current, as Home offers none from a stale read).
 */
export function offeredIn(snapshot: HomeHeld | null | undefined, frameId: string): Action[] {
  const status = frameStatusIn(snapshot, frameId);
  return status === null || snapshot?.homeFailed === true ? [] : offeredActions(status);
}

/** Whether the Frame's Player reports for it now: its picture is presented, or it is dark on purpose. */
export function piReports(status: FrameStatus | null | undefined): boolean {
  return status != null && (status.word === "showing" || status.word === "resting" || status.word === "needs-a-look");
}

/** The Frame page tab a Frame's setup is finished on: Position for a Position to check, Hardware for the
 * rest; else `fallback` (what is wrong with a Frame is never on its own page). */
export function tabForStatus<T extends string>(status: FrameStatus | null | undefined, fallback: T): T | "position" | "hardware" {
  if (status?.setup == null) return fallback;
  return status.setup === "check-position" ? "position" : "hardware";
}

/** A Frame's page, at the tab its setup waits on, else Overview. */
export function frameHref(frameId: string, status: FrameStatus | null | undefined): string {
  try {
    return formatRoute({ section: "wall", id: frameId, tab: tabForStatus(status, "overview") });
  } catch {
    return formatRoute({ section: "wall" });
  }
}

/** Whether a Frame in this word gets a row on Home and Find the cause; a Frame in setup never does. */
export function needsALook(status: FrameStatus): boolean {
  return status.word === "not-showing" || status.word === "cant-tell" || status.word === "needs-a-look";
}

// --- Lines.

/** "3 of 12" for a step with a count. */
function countOf(done: number | null | undefined, total: number | null | undefined): string {
  return done != null && total != null ? `, ${done} of ${total}` : "";
}

/** "since 21:04": when the Frame's word began, by Central's clock. */
export function sinceWords(status: FrameStatus, now: number | null): string {
  return `since ${instantWords(status.since, now)}`;
}

/** What only matters later, on a Frame that needs a look while its display is off on purpose: "won't show at 07:00"; else null. */
export function laterNote({ because }: Pick<FrameStatus, "because">, now: number | null): string | null {
  if (because.row !== "wont-show") return null;
  return because.until != null ? `won't show at ${instantWords(because.until, now)}` : "won't show when its display is next due on";
}

/** What plays, with when it ends by itself: "Evenings · until 23:00". */
export function playingWords(playing: Playing, now: number | null): string {
  const name = PLAYING_WORDS[playing.kind](playing.name);
  return playing.until != null ? `${name} · until ${instantWords(playing.until, now)}` : name;
}

/**
 * What a Frame is doing, in one line under its chip: what plays and until when; why it rests and
 * until when; its setup step; or what it waits on. A paused Frame is Showing and says "Paused until
 * 22:04" (finding F3). Null: nothing more to say than the chip; so for Not showing, Can't tell and Needs a
 * look, whose row has the time and the way on.
 */
export function tileLine({ status, playing }: Pick<FramePlace, "status" | "playing">, now: number | null = null): string | null {
  if (status.setup !== null) return SETUP_LINES[status.setup];
  if (status.override?.kind === "pause" && status.word === "showing") {
    return status.override.until != null ? `Paused until ${instantWords(status.override.until, now)}` : "Paused";
  }
  if (status.word === "showing") return playing == null ? null : playingWords(playing, now);
  if (status.word === "resting") {
    if (status.because.row === "nothing-wanted") return NOTHING_TO_SHOW;
    const why = status.because.power == null ? null : POWER_WORDS[status.because.power];
    if (why === null) return null;
    return status.because.until != null ? `${why} until ${instantWords(status.because.until, now)}` : why;
  }
  if (status.word === "getting-ready" && status.progress != null) {
    return `${PROGRESS_WORDS[status.progress.step]}${countOf(status.progress.done, status.progress.total)}`;
  }
  return null;
}

/** A status in one line with its time, where there is no chip: "Not showing since 21:04.", "Resting since 21:00: Night off until 07:00." */
export function statusLine(status: FrameStatus | null | undefined, now: number | null = null): string {
  const { label } = statusVerdict(status);
  if (status == null) return `${label}.`;
  const line = tileLine({ status, playing: null }, now);
  const lead = status.setup === null ? `${label} ${sinceWords(status, now)}` : label;
  return `${lead}${line === null ? "" : `: ${line}`}.`;
}

/** A Frame's page header: its chip, since when, and where the cause is stated (absent: no link is due). */
export interface FrameHeaderView {
  /** null: Home has not been read yet. */
  chip: FrameChip | null;
  since: string | null;
  cause: { at: CausePlace | null } | null;
}

/** The header of one Frame for what the snapshot holds. Nothing current to go by: Can't tell since the last
 * read, and no link, since what stands there may be over. */
export function frameHeader(snapshot: HomeHeld | null | undefined, refreshFailed: boolean, frameId: string): FrameHeaderView {
  const now = snapshot?.readAt ?? null;
  const last = staleSince(snapshot, refreshFailed);
  if (last !== null) return { chip: frameChip(null), since: `since ${instantWords(last, now)}`, cause: null };
  if (snapshot?.home == null) return { chip: refreshFailed || snapshot?.homeFailed === true ? frameChip(null) : null, since: null, cause: null };
  const status = frameStatusIn(snapshot, frameId);
  return {
    chip: frameChip(status),
    since: status === null || status.setup !== null ? null : sinceWords(status, now),
    cause: status !== null && needsALook(status) ? { at: status.cause_at ?? null } : null,
  };
}

// --- The house.

const counted = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

/**
 * The house's Frames counted by word, worst first: "6 Frames showing, 2 resting". A Frame in setup
 * is counted apart ("1 to set up"): setup is not status. Null with no Frame.
 */
export function houseCounts(home: HomeView): string | null {
  const statuses = framePlaces(home).map((place) => place.status);
  const words = WORST_FIRST.flatMap((word) => {
    const count = statuses.filter((status) => status.word === word).length;
    return count === 0 ? [] : [[count, STATUS_WORDS[word].toLowerCase()] as const];
  });
  const setup = statuses.filter((status) => status.word === null).length;
  const said = [
    ...words.map(([count, word], index) => (index === 0 ? `${counted(count, "Frame", "Frames")} ${word}` : `${count} ${word}`)),
    ...(setup > 0 ? [words.length === 0 ? `${counted(setup, "Frame", "Frames")} to set up` : `${setup} to set up`] : []),
  ];
  return said.length === 0 ? null : said.join(", ");
}

/** A house trouble as its card says it. */
export function houseProblemView(problem: Problem, now: number | null): { verdict: StatusVerdict; since: string; what: string } {
  const word = HOUSE_PROBLEM_WORD[problem.code];
  return { verdict: verdict(STATUS_SEVERITY[word], STATUS_WORDS[word]), since: instantWords(problem.since, now),
    what: HOUSE_PROBLEM_LINES[problem.code] };
}

// --- Overrides, and now and next.

/** Central's own words for who did something, where the console cannot name them: an audit value
 * (central/actor.py: "person:op_…", "console", "scheduler", …) is Central's to put a name to, so it
 * is never shown as it is. */
const AUDIT_VALUE = /^(?:(?:person|client):op_[a-z2-7]{16}|console|api-token|scheduler|library-check|node|central|home-assistant)$/;

/** Who did something, in words, or null where nothing can be said: an audit value is never shown. */
export function whoWords(by: string | null | undefined): string | null {
  return by == null || by === "" || AUDIT_VALUE.test(by) ? null : by;
}

/**
 * An override as its banner says it: a hold ("Off — by Matt · until 23:00"), a takeover ("Showing
 * “Holiday” until 22:04") or a pause ("Paused until 22:04"), and the Frames it covers by name.
 */
export function overrideView(override: Override, names: Readonly<Record<string, string>>, now: number | null):
{ kind: OverrideKind; label: string; title: string; frames: string; back: string } {
  const until = override.until != null ? instantWords(override.until, now) : null;
  const who = whoWords(override.by);
  const by = who !== null ? ` — by ${who}` : "";
  const title = override.kind === "power-hold"
    ? `${override.power === "on" ? "On" : "Off"}${by}${until !== null ? ` · until ${until}` : " · until you resume"}`
    : override.kind === "takeover"
      ? `Showing “${override.name ?? "Show now"}”${by}${until !== null ? ` until ${until}` : ""}`
      : `Paused${by}${until !== null ? ` until ${until}` : ""}`;
  return {
    kind: override.kind,
    label: OVERRIDE_WORDS[override.kind].label,
    title,
    frames: override.frame_ids.map((frameId) => names[frameId] ?? frameId).join(", "),
    back: OVERRIDE_WORDS[override.kind].back,
  };
}

/** A wall's now and next as two lines: "Evenings · until 23:00" and "Mornings · 07:00". */
export function nowNextWords(entry: NowNext | undefined, now: number | null): { now: string | null; next: string | null } {
  return {
    now: entry?.now == null ? null : playingWords(entry.now, now),
    next: entry?.next == null ? null : `${entry.next.name} · ${instantWords(entry.next.at, now)}`,
  };
}
