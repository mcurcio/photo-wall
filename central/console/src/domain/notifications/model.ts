import type { Verdict } from "../../patterns/health-badge";
import type { ChannelRefusal, ChannelView, NotificationSettings, ProblemView } from "../../generated/contract";
import { formatRoute } from "../../routes.js";

/* Settings › Notifications (decision 0050), pure: every word the page says of who is told, when, and
 * what needed a person. Central decides what is a problem and words it; the page never judges again. */

export const NOTIFICATIONS_NOT_READ_WORDS = "Central did not answer with the notifications.";
export const NOTIFICATIONS_STALE_WORDS = "Central did not answer just now; these are the notifications as last read.";

export type ChannelKind = ChannelView["kind"];

/** Each kind of channel: its name, and what its address is and where it comes from. */
export const KINDS: Record<ChannelKind, { name: string; address: string; help: string }> = {
  discord: {
    name: "Discord", address: "Webhook address",
    help: "In Discord: Channel settings › Integrations › Webhooks › Copy Webhook URL.",
  },
  ntfy: {
    name: "ntfy", address: "Topic address",
    help: "The topic you follow in the ntfy app, as https://ntfy.sh/your-topic. Anyone who knows it can read it.",
  },
  webhook: {
    name: "Webhook", address: "Address",
    help: "Central posts the message there as JSON. A Home Assistant webhook automation is one.",
  },
};

export const CHANNEL_REFUSAL_WORDS: Record<ChannelRefusal, string> = {
  "address-invalid": "That is not a web address. It starts with https:// or http://.",
  "not-a-discord-webhook": "That is not a Discord webhook address. It starts with https://discord.com/api/webhooks/.",
  "not-an-ntfy-topic": "That address has no topic. It ends with the topic's name, as https://ntfy.sh/your-topic.",
  "unknown-channel": "It was removed in the meantime.",
  "too-many-channels": "There are ten already. Remove one first.",
};

/** Why a write did not happen, in words. */
export function refusalWords(error: string): string {
  if (error in CHANNEL_REFUSAL_WORDS) return CHANNEL_REFUSAL_WORDS[error as ChannelRefusal];
  return error === "unreachable" ? "Central did not answer." : `Central refused it (${error}).`;
}

/** "Discord · discord.com": all the page ever shows of an address. */
export const placeWords = (channel: Pick<ChannelView, "kind" | "host">): string => `${KINDS[channel.kind].name} · ${channel.host}`;

/** Why a message did not arrive, from how the send ended. */
function failureWords(host: string, outcome: string): string {
  const status = /^status-(\d+)$/.exec(outcome)?.[1];
  if (status === undefined) return `${host} did not answer.`;
  return status === "404" || status === "401" || status === "403"
    ? `${host} refused it (${status}): the address may have been withdrawn.` : `${host} answered ${status}.`;
}

/** How the newest message to a channel ended (a test included). */
export function channelVerdict(channel: ChannelView, since: (at: number) => string): Verdict {
  if (!channel.enabled) return { severity: "unknown", label: "Off", receipt: null };
  if (channel.last_tried_at === null || channel.last_outcome === null) {
    return { severity: "unknown", label: "Not tried yet", receipt: "Send a test to see it arrive." };
  }
  return channel.last_outcome === "sent"
    ? { severity: "ok", label: "Working", receipt: `Last sent ${since(channel.last_tried_at)}` }
    : { severity: "alarm", label: "Not sent", receipt: `${since(channel.last_tried_at)}: ${failureWords(channel.host, channel.last_outcome)}` };
}

/** The choices for how long something stays wrong before anyone is told; the kept one is always among them. */
export function tellAfterOptions(current: number): { value: string; label: string }[] {
  const minutes = [...new Set([5, 15, 30, 60, 120, current])].sort((a, b) => a - b);
  return minutes.map((each) => ({ value: String(each), label: minutesWords(each) }));
}

/** "15 minutes", "1 hour", "2 hours". */
export function minutesWords(minutes: number): string {
  if (minutes % 60 !== 0) return minutes === 1 ? "1 minute" : `${minutes} minutes`;
  return minutes === 60 ? "1 hour" : `${minutes / 60} hours`;
}

export const DEFAULT_TELL_AFTER = 15;

/** Where a problem is put right: the Frame's page, the Node's at its part, or Hardware for Central. */
export function problemHref(problem: Pick<ProblemView, "layer" | "subject" | "part">): string {
  if (problem.layer === "frame") return formatRoute({ section: "wall", id: problem.subject, tab: "overview" });
  if (problem.layer === "central") return formatRoute({ section: "hardware" });
  return formatRoute({ section: "hardware", id: problem.subject,
    part: problem.layer === "node" || problem.layer === "player" ? problem.layer : problem.part });
}

export type ProblemStage = "now" | "easing" | "over";

export const stageOf = (problem: ProblemView): ProblemStage =>
  problem.ended_at !== null ? "over" : problem.clear ? "easing" : "now";

const STAGES: Record<ProblemStage, Pick<Verdict, "severity" | "label">> = {
  now: { severity: "alarm", label: "Wrong now" },
  easing: { severity: "notice", label: "Not wrong just now" },
  over: { severity: "ok", label: "Over" },
};

/** A problem's state, and since when. */
export function problemVerdict(problem: ProblemView, since: (at: number) => string): Verdict {
  const stage = stageOf(problem);
  const receipt = problem.ended_at === null ? `Since ${since(problem.began_at)}` : `${since(problem.began_at)} to ${since(problem.ended_at)}`;
  return { ...STAGES[stage], receipt };
}

/** When a person was told of it, and if nobody was, why. */
export function toldWords(problem: ProblemView, settings: NotificationSettings, channels: readonly ChannelView[],
  since: (at: number) => string): string {
  if (problem.told_at !== null) return since(problem.told_at);
  if (problem.ended_at !== null) return "Nobody";
  if (!channels.some((channel) => channel.enabled)) return "Nobody: choose where to be told";
  return `Not yet: that takes ${minutesWords(settings.tell_after_minutes)} outside quiet time`;
}
