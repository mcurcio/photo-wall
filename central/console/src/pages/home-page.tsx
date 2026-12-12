import { useMemo, useState } from "react";
import type * as React from "react";

import { type EverydayCommands, useEverydayActions } from "../domain/everyday-actions";
import { framePlaces, type HomeHeld, staleSince } from "../domain/frame-status";
import { HomeBoard, type HomeState } from "../domain/home-board";
import { LibraryHealthCard } from "../domain/library-health-card";
import { SourcesInDoubt, type SourcesRead, sourcesToShow } from "../domain/room-lights/sources-in-doubt";
import type { Override } from "../generated/contract";
import { formatRoute, isPlainClick } from "../routes.js";
import { sinceTime } from "../timeWords.js";
import { Link } from "../ui/link";

type Sent = { ok: true } | { ok: false; error: string };

/**
 * Home's writes, handed in by its route (homeCommands.js): each is its owner's own route. The page
 * and its domain components name no write themselves. The everyday actions (decision 0036, slice 3) are
 * domain/everyday-api.ts's.
 */
export interface HomeCommands extends EverydayCommands {
  hold: (power: "on" | "off", requestId: string) => Promise<Sent>;
  resumeSchedule: (frameIds: string[]) => Promise<Sent>;
}

export interface HomePageProps {
  snapshot: HomeHeld | null;
  /** The newest snapshot read failed: what is shown is the last one that answered. */
  refreshFailed: boolean;
  /** Read the snapshot, Home's document with it, now: after every action. */
  refresh: () => Promise<unknown>;
  commands: HomeCommands;
  /** The photo library connections, read by the route (null: not read yet). */
  library: { connections: readonly React.ComponentProps<typeof LibraryHealthCard>["connection"][] | null } | null;
  /** The room lights Central is in doubt of, read by the route, and the lights' names. */
  sources: SourcesRead;
  lightNames: Readonly<Record<string, string>>;
  /** A tile or a link to a Frame was followed: its page takes focus. */
  onVisitFrame: (frameId: string) => void;
}

const uuid = () => crypto.randomUUID();

/** Why Central did not take a press, in words; its code is Central's own and is never shown. */
function notChanged(error: string): string {
  return error === "unreachable" ? "Not changed: Central did not answer. Press it again."
    : "Not changed: Central did not take it. Read the page again, then press it again.";
}

/**
 * Home (`#/home`, T1; decision 0036): the console's landing. It shows Home's one document (read
 * with the snapshot, every 5 s and at once after an action: finding F2) through `HomeBoard`, and
 * owns only what a press starts: All off and All on, and Resume schedule; and the everyday actions (decision
 * 0036, slice 3: Skip and Previous on a wall or a Frame, Pause and Carry on, Never show, Back to normal),
 * through domain/everyday-actions.tsx.
 *
 * What is wrong with the house itself comes first: Central's own problems, then what the console's other
 * reads found and Central's status does not carry: the room lights Central is in doubt of, and a photo library
 * connection that needs a look while no Frame's row, and no problem of Central's, leads to it already.
 * A Node whose photos play changes nothing here: Hardware says it.
 */
export function HomePage({
  snapshot, refreshFailed, refresh, commands, library, sources, lightNames, onVisitFrame,
}: HomePageProps) {
  const home = snapshot?.home ?? null;
  const now = snapshot?.readAt ?? null;
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);

  const places = useMemo(() => framePlaces(home), [home]);
  const names = useMemo(() => Object.fromEntries(places.map((place) => [place.frame_id, place.name])), [places]);

  const state: HomeState = snapshot === null ? { kind: "loading" }
    : home === null ? (snapshot.homeFailed === true || refreshFailed ? { kind: "error" } : { kind: "loading" })
      : { kind: "ready", home, staleSince: staleSince(snapshot, refreshFailed) };

  const press = async (send: () => Promise<Sent>, taken: string) => {
    setBusy(true);
    setSaid(null);
    const answer = await send();
    setSaid(answer.ok ? taken : notChanged(answer.error));
    await refresh().catch(() => {});
    setBusy(false);
  };
  const onHold = (power: "on" | "off") => void press(() => commands.hold(power, uuid()), `Holding every display ${power}.`);
  const onResume = (override: Override) => void press(() => commands.resumeSchedule([...override.frame_ids]), "Schedule resumed.");
  const everyday = useEverydayActions({ commands, names, now, refresh });
  const frameLink = (frameId: string) => (
    <Link href={formatRoute({ section: "wall", id: frameId, tab: "overview" })}>{names[frameId] ?? frameId}</Link>
  );

  const ledToLibrary = (home?.house.problems ?? []).some((problem) => problem.cause_at?.kind === "library")
    || places.some(({ frame_id: id, status }) => status.cause_at?.kind === "library" && (home?.house.frames ?? []).includes(id));
  const looks = ledToLibrary ? [] : (library?.connections ?? []).filter((connection) => connection.health.state === "needs_a_look");
  const more = sourcesToShow(sources) || looks.length > 0 ? (
    <>
      <SourcesInDoubt read={sources} names={lightNames} since={(at) => sinceTime(at)} frameLink={frameLink}
        lightsHref={formatRoute({ section: "lights" })} />
      {looks.map((connection) => <LibraryHealthCard key={connection.connection_ref} connection={connection} />)}
    </>
  ) : undefined;

  return (
    <>
      <HomeBoard state={state} now={now} busy={busy || everyday.busy} said={said}
        onHold={onHold} onResume={onResume} onAction={everyday.onAction} onEnd={everyday.onEnd}
        onWallAction={(wall, kind) => everyday.onWallAction(wall.surface_id, kind)} onRetry={everyday.onRetry}
        onOpenFrame={(frameId, event) => { if (isPlainClick(event)) onVisitFrame(frameId); }}
        more={more} />
      {everyday.toast}
    </>
  );
}
