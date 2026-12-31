import type {
  InstallRefusal, PlayerVersionView, ReleasesView, ReleaseTag, ReleaseView,
} from "../../generated/contract";
import { appHandle, clock, words } from "../../facts.js";
import { gigabytes } from "../../health.js";

/*
 * Releases in the console's words: a version per Node (Q2 A, 2026-10-16). Pure: no React, no
 * request. Central keeps no wall-wide selection: each Node starts its own version, and a Node
 * with none starts the newest ready stable release (`default`). The Releases page, a Node's
 * Install and Update the wall say Central's facts and refusals with these words.
 */

/** Why Central would not put a release on a Node, or on the wall (contract InstallRefusal). */
export const INSTALL_REFUSAL_WORDS: Record<InstallRefusal, string> = {
  unknown_player: "Central does not know this Node.",
  unknown_version: "Central's list of releases has no such release.",
  not_deployable: "Central cannot put this release on a Node: its upload was refused.",
};

/** A refusal in words: an InstallRefusal code's own sentence, else the code Central served. A lost
 * answer is no refusal: releases.js `answerLost` says it in sendOutcome.js's one "unknown" wording. */
export function refusalWords(error: string): string {
  if (Object.hasOwn(INSTALL_REFUSAL_WORDS, error)) return INSTALL_REFUSAL_WORDS[error as InstallRefusal];
  return `Central refused it (${error}).`;
}

/** "1.2 GB", or "less than 0.1 GB". */
export function downloadSize(bytes: number | null): string {
  return Number(bytes) < 1e8 ? "less than 0.1 GB" : `${gigabytes(bytes)} GB`;
}

/** Whether Central may put this release on a Node: its upload was not refused. */
export const deployable = (release: ReleaseView): boolean => release.problem === null;

/** A release's state in one phrase: "Rejected: …", else its readiness; null when Central did not serve it. */
export function readinessWords(release: ReleaseView): string | null {
  if (!deployable(release)) return `Rejected: ${words(release.problem)}`;
  switch (release.readiness) {
    case "ready":
      return "Ready";
    case "downloading":
      return `Downloading · ${downloadSize(release.missing_bytes)} left`;
    case "not_downloaded":
      return "Not downloaded";
    case "failed":
      return `Failed: ${words(release.readiness_reason)}`;
    default:
      return null;
  }
}

/** What a Node that starts this release meets now, said in every confirmation that puts it on. */
export function readinessLine(release: ReleaseView): string {
  const { version } = release;
  switch (release.readiness) {
    case "ready":
      return `Ready: Central has every file of ${version}.`;
    case "downloading":
      return `Downloading: Central still has ${downloadSize(release.missing_bytes)} of ${version} to download; a `
        + "Node that starts it before then waits for the download.";
    case "not_downloaded":
      return `Not downloaded: a Node that starts ${version} waits while Central downloads it.`;
    case "failed":
      return `Failed: Central could not download ${version} (${words(release.readiness_reason)}); a Node that `
        + "starts it waits while Central tries again.";
    default:
      return `Central did not serve whether ${version} is downloaded.`;
  }
}

/** The version a Node starts next: its own, else the default (none chosen). */
export const bootsNext = (player: PlayerVersionView, view: ReleasesView): ReleaseTag | null =>
  player.version ?? (player.chosen ? null : view.default);

/** One release as the Releases page lists it. */
export interface ReleaseRow {
  version: ReleaseTag;
  release: ReleaseView;
  /** Its readiness or why it was rejected; null: Central did not serve the readiness. */
  readiness: string | null;
  /** "Base v1.2.0 · app 9f8e7d…" / "Base v1.2.0 · no app"; null while rejected. */
  contents: string | null;
  prerelease: boolean;
  deployable: boolean;
  /** The Nodes that start it next, by name. */
  bootedBy: string[];
  /** Whether a Node with no version of its own starts it. */
  isDefault: boolean;
}

/** Every release Central observed, newest first, each with the Nodes that start it next. */
export function releaseRows(view: ReleasesView): ReleaseRow[] {
  return view.releases.map((release) => ({
    version: release.version,
    release,
    readiness: readinessWords(release),
    contents: !deployable(release) || release.base_tag === null ? null
      : `Base ${release.base_tag} · ${release.app_environment_sha256 === null ? "no app" : `app ${appHandle(release.app_environment_sha256)}`}`,
    prerelease: !release.stable,
    deployable: deployable(release),
    bootedBy: view.players.filter((player) => bootsNext(player, view) === release.version).map((player) => player.name),
    isDefault: view.default === release.version,
  }));
}

/** What an install in progress is doing, in words. */
const INSTALL_WORDS: Record<NonNullable<PlayerVersionView["install"]>, (version: string) => string> = {
  downloading: (version) => `Installing ${version}: Central is downloading it`,
  restarting: (version) => `Installing ${version}: the Node is restarting onto it`,
};

/** An install's progress in words, for the version it puts on. */
export const installWords = (install: NonNullable<PlayerVersionView["install"]>, version: string): string =>
  INSTALL_WORDS[install](version);

const WENT_BACK_WORDS: Record<NonNullable<PlayerVersionView["went_back"]>["because"], (version: string) => string> = {
  player_down: (version) => `${version} did not come up: its Player was not running.`,
  cannot_draw: (version) => `${version} did not come up: its Player could not draw.`,
  start_unfinished: (version) => `${version} did not come up: its Player was still starting after 30 minutes.`,
  never_started: (version) => `${version} did not come up: the Node started twice and never ran well on it.`,
};

/** Why a Node went back from a version, in a sentence. */
export const wentBackWords = (wentBack: NonNullable<PlayerVersionView["went_back"]>): string =>
  WENT_BACK_WORDS[wentBack.because](wentBack.version);

/** One Node as the Releases page lists it. */
export interface NodeVersionRow {
  serial: string;
  name: string;
  /** The release it starts next: "v1.2.0", "v1.2.0 · newest ready" (none chosen), or why none. */
  version: string;
  /** The version it started before its last change, or null. */
  previous: string | null;
  /** An install's progress, or null. */
  install: string | null;
  /** That Central put it back to an earlier version, from which and why (decision 0053), or null. */
  wentBack: string | null;
  /** The base its host last reported running, or that it did not report this start. */
  running: string;
}

/** One row per Node: its version (the newest ready release when none is chosen), its previous, an
 * install's progress and what its host last reported running. */
export function versionRows(view: ReleasesView): NodeVersionRow[] {
  return view.players.map((player) => {
    const next = bootsNext(player, view);
    return {
      serial: player.serial,
      name: player.name,
      version: next === null ? "No release is ready to start" : player.chosen ? next : `${next} · newest ready`,
      previous: player.previous,
      install: player.install === null ? null : installWords(player.install, next ?? "a release"),
      wentBack: wentBackLine(player),
      running: player.running === null ? "Not reported on this start" : `Base ${player.running}`,
    };
  });
}

/** What a Node's own page says of its version, and the release it offers there. */
export interface NodeUpdate {
  serial: string;
  /** An install's progress, or null. */
  install: string | null;
  /** That Central put it back to an earlier version, from which and why, or null. */
  wentBack: string | null;
  /** The newest ready release (Central's `default`), when it is newer than the one the Node starts next and not one
   * it went back from; null: none. */
  offer: ReleaseView | null;
  /** The version it starts next, when that is not the one it runs; null: the same, or not known. */
  next: ReleaseTag | null;
}

/** The Node `deviceId` in the Releases read, for its own page; null: not read, or Central lists it with no
 * version. `running`: the version it states it runs. */
export function nodeUpdate(view: ReleasesView | null, deviceId: string, running: string | null): NodeUpdate | null {
  const player = view?.players.find((each) => each.device_id === deviceId);
  if (view == null || player === undefined) return null;
  const next = bootsNext(player, view);
  const target = view.default;
  const at = (version: ReleaseTag | null) => view.releases.findIndex((release) => release.version === version);
  // The list is newest first; a version older than all it holds is not in it.
  const newer = target !== null && target !== next && (at(next) === -1 || at(target) < at(next));
  return {
    serial: player.serial,
    install: player.install === null ? null : installWords(player.install, next ?? "a release"),
    wentBack: wentBackLine(player),
    offer: newer && player.install === null && player.went_back?.version !== target
      ? view.releases[at(target)] ?? null : null,
    next: next === null || running === null || next === running ? null : next,
  };
}

/** Why a Node went back, and to what, when it did; else null. */
const wentBackLine = ({ went_back: back }: PlayerVersionView): string | null => (back === null ? null
  : `${wentBackWords(back)} Central put back the last version it ran well on, at ${clock(back.at)}.`);

/** Whether `version` was put on every Node Central knows: each starts it next by its own choice, or went back from
 * it because it did not come up there (Update the wall then says so on that Node's row). */
export function wallOn(view: ReleasesView, version: ReleaseTag): boolean {
  return view.players.length > 0 && view.players.every((player) => player.chosen && (player.version === version || player.went_back?.version === version));
}

/** The one version every Node started before (Undo), or null when they differ or none has one. */
export function wallPrevious(view: ReleasesView): ReleaseTag | null {
  const previous = new Set(view.players.map((player) => player.previous));
  if (previous.size !== 1) return null;
  const [only] = previous;
  return only ?? null;
}

/** The release Update the wall opens on: the default (newest ready stable), else the newest deployable stable. */
export function updateTarget(view: ReleasesView | null): ReleaseTag | null {
  if (view === null) return null;
  return view.default ?? view.releases.find((release) => release.stable && deployable(release))?.version ?? null;
}
