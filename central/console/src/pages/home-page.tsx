import { useCallback, useMemo, useState } from "react";
import type * as React from "react";

import type { WallAsk } from "../domain/everyday-words";
import { UNKNOWN_FRAME } from "../domain/fed-frame";
import { askOn, type FrameCommands, press as pressAction, useFrameAsks, usePauseSeconds } from "../domain/frame-asks";
import { framePlaces, type HomeHeld, staleSince } from "../domain/frame-status";
import { type Everyday, HomeBoard, type HomeState } from "../domain/home-board";
import { useNeverShowToast } from "../domain/never-show-list";
import { LibraryHealthCard } from "../domain/library-health-card";
import { SourcesInDoubt, type SourcesRead, sourcesToShow } from "../domain/room-lights/sources-in-doubt";
import { type UnreachedRead, UnreachedNodes, useUnreached } from "../domain/unreached-nodes";
import type { FramePlace, Override } from "../generated/contract";
import { formatRoute, isPlainClick } from "../routes.js";
import { sinceTime } from "../timeWords.js";
import { Link } from "../ui/link";

type Sent = { ok: true } | { ok: false; error: string };

/**
 * Home's writes, handed in by its route (homeCommands.js): each is its owner's own route. The page
 * and its domain components name no write themselves.
 */
export interface HomeCommands extends FrameCommands {
  hold: (power: "on" | "off", requestId: string) => Promise<Sent>;
  resumeSchedule: (frameIds: string[]) => Promise<Sent>;
  /** The Nodes that do not hold the present Night off and holds. */
  readUnreached: () => Promise<UnreachedRead>;
  /** Back to normal: a Show now finishes, so each Frame shows what its schedule has now. */
  backToNormal: (runId: string) => Promise<Sent>;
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
 * owns only what a press starts: All off and All on, the banners' ways back, the everyday actions of a tile's
 * menu (each a request kept outside the page, domain/frame-asks.ts) and the toast after Never show.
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
  const [held, setHeld] = useState(false);      // All off, All on or Resume schedule was pressed here
  const unreached = useUnreached(commands.readUnreached, held, now);

  const places = useMemo(() => framePlaces(home), [home]);
  useFrameAsks(home === null ? null : places, now);
  const pauseSeconds = usePauseSeconds(commands.readEverydayDefaults);
  const names = useMemo(() => Object.fromEntries(places.map((place) => [place.frame_id, place.name])), [places]);

  const state: HomeState = snapshot === null ? { kind: "loading" }
    : home === null ? (snapshot.homeFailed === true || refreshFailed ? { kind: "error" } : { kind: "loading" })
      : { kind: "ready", home, staleSince: staleSince(snapshot, refreshFailed) };

  const press = async (send: () => Promise<Sent>, taken: string) => {
    setBusy(true);
    setSaid(null);
    const answer = await send();
    setSaid(answer.ok ? taken : notChanged(answer.error));
    if (answer.ok) setHeld(true);
    await refresh().catch(() => {});
    setBusy(false);
  };
  const onHold = (power: "on" | "off") => void press(() => commands.hold(power, uuid()), `Holding every display ${power}.`);
  const ways = useMemo(() => ({
    "power-hold": async (override: Override) => {
      const answer = await commands.resumeSchedule([...override.frame_ids]);
      if (answer.ok) {
        setSaid("Schedule resumed.");
        setHeld(true);
      }
      return answer;
    },
    pause: (override: Override) => commands.carryOn(override.id).then((answer) => (answer.ok ? { ok: true as const } : answer)),
    takeover: (override: Override) => commands.backToNormal(override.id),
  }), [commands]);
  const pressed = useCallback(() => { void refresh().catch(() => {}); }, [refresh]);
  const { toast, shown: neverShown } = useNeverShowToast({ undo: commands.undoNeverShow, places, onChanged: pressed });
  const everyday: Everyday = {
    askOn,
    pauseSeconds,
    onAsk: (place: FramePlace, action: WallAsk) => {
      void pressAction(place, action, commands, { pauseSeconds }).then((outcome) => {
        if (outcome.kind === "never-show") neverShown(outcome.added, place.name);
        pressed();
      });
    },
  };
  const frameLink = (frameId: string) => (
    <Link href={formatRoute({ section: "wall", id: frameId, tab: "overview" })}>{names[frameId] ?? UNKNOWN_FRAME}</Link>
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
    <HomeBoard state={state} now={now} busy={busy} said={said}
      unreached={<UnreachedNodes nodes={unreached} />}
      onHold={onHold} ways={ways} onPressed={pressed} everyday={everyday} toast={toast}
      onOpenFrame={(frameId, event) => { if (isPlainClick(event)) onVisitFrame(frameId); }}
      more={more} />
  );
}
