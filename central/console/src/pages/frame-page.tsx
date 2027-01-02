import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BindingFacet } from "../BindingFacet.jsx";
import { UNKNOWN_FRAME } from "../domain/fed-frame";
import { FrameDisplay } from "../domain/frame-display";
import type { WallAsk } from "../domain/everyday-words";
import { frameActions } from "../domain/frame-actions";
import { askOn, type FrameCommands, press as pressAction, useFrameAsks, usePauseSeconds } from "../domain/frame-asks";
import { frameHeader, type HomeHeld, framePlaces, frameStatusIn, staleSince, tileLine } from "../domain/frame-status";
import { FrameAskSlot } from "../domain/frame-ask-slot";
import { useNeverShowToast } from "../domain/never-show-list";
import { shapeOf } from "../domain/presented-picture";
import { FrameNotReached } from "../domain/frame-not-reached";
import { FrameOverview } from "../domain/frame-overview";
import { FrameSetup, useDarkPage } from "../domain/frame-setup/frame-setup";
import { SittingStep } from "../domain/frame-setup/sitting-step";
import { useFrameSetup } from "../domain/frame-setup/use-frame-setup";
import { FrameLightingTab } from "../domain/frame-lighting/frame-lighting-tab";
import type { PaperProfileChoice } from "../domain/frame-lighting/model";
import { FrameDraftFit, FramePhotos } from "../domain/frame-photos";
import { listPaperProfiles } from "../domain/paper-profiles/api";
import { FramePicture } from "../domain/frame-picture";
import { useDisplaySetup } from "../domain/measured-setup";
import { PictureHistory } from "../domain/picture-history";
import { PositionHistory } from "../domain/position-history";
import { FramePosition, type PixelSize } from "../domain/frame-position";
import { FrameInput, FramePower } from "../domain/frame-power";
import { useFrameWhy } from "../domain/frame-why";
import { FrameFacts, type Readiness } from "../domain/frame-facts";
import { FrameTurn } from "../domain/frame-turn";
import type { Turn } from "../domain/turn-words";
import type { HostsRead } from "../domain/hosts-read";
import { readDrawn, readRoomLights } from "../domain/room-lights/api";
import { DrawnLine } from "../domain/room-lights/drawn-line";
import { colourLineSaid, colourSensorNames, drawnOf, lightNames } from "../domain/room-lights/model";
import type { DrawnView, RoomLightsView } from "../generated/contract";
import { isBound } from "../join.js";
import { useFrameAdjustment } from "../liveAdjustment.js";
import { renameFrame } from "../framesApi.js";
import { EntityHeader } from "../patterns/entity-header";
import { EmptyState, EntityPage } from "../patterns/entity-page";
import { UndoToast } from "../patterns/undo-toast";
import { homeCommands } from "../homeCommands.js";
import { LeaveGuard } from "../patterns/leave-guard";
import { usePictureSession } from "../pictureSession.js";
import { useMutate } from "../useMutate.js";
import { fedBy, piHref } from "../players.js";
import { usePolledRead } from "../polledRead.js";
import { formatRoute, routeIdName, type Tab } from "../routes.js";
import { sinceTime } from "../timeWords.js";
import { Tabs } from "../ui/tabs";
import { FrameQueueSection } from "./frame-queue-section";
import { FramePageHeader } from "./frame-page-header";
import type { NameAnswer } from "../domain/given-name";

/** The Frame's everyday actions: the port Home's tiles press through too (homeCommands.js). */
const commands = homeCommands as unknown as FrameCommands;

export interface FramePageProps {
  snapshot: object | null;
  /** The newest snapshot read failed: what is shown is the last one that answered. */
  refreshFailed: boolean;
  bootFacts: object | null;
  hosts: HostsRead | null;
  frameId: string;
  tab: Tab;
  onTab: (tab: Tab) => void;
  /** A visit's request to move focus to the page's heading (wallState.js), spent once. */
  focusRequest: number | null;
  onFocusDone: () => void;
}

interface Frame {
  id: string;
  name?: string;
  surface_id: string;
  generation?: number;
  device_id?: string | null;
  output_id?: string | null;
  calibration?: { revision?: number; fit?: object };
  /** How the Frame's screen hangs (Central's `turn`; set on the Hardware tab). */
  turn?: Turn;
  /** The Frame's screen, the mode as built (Central's `screen_px`); null when not known. */
  screen_px?: [number, number] | null;
  /** The Display seen there's own size in millimetres (its EDID's); null when none is stated. */
  display_mm?: [number, number] | null;
  readiness?: Readiness;
}

const TABS = [
  { value: "overview", label: "Overview" },
  { value: "position", label: "Position" },
  { value: "lighting", label: "Lighting" },
  { value: "picture", label: "Picture" },
  { value: "power", label: "Power" },
  { value: "hardware", label: "Hardware" },
] as const;

/** The Frame's screen size as History says an entry's box in it; null when not known. */
function screenSize(frame: Frame): PixelSize | null {
  return frame.screen_px == null ? null : { width: frame.screen_px[0], height: frame.screen_px[1] };
}

/** How often the house's lights are read while the Lighting or Position tab is shown: a light's
 * state and a Sensor's reading stay current beside the light that views it. */
const HOUSE_CADENCE_MS = 5000;
// The tabs that share the Frame's live session (Position's and the lighting's).
const SESSION_TABS: readonly Tab[] = ["position", "lighting"];
// The tabs whose settings wait while the Frame can't be reached.
const SETTING_TABS: readonly Tab[] = ["position", "lighting", "picture", "power"];

/**
 * What the Frame's lighting chooses from and its history names, while `open`: the house's room
 * lights and Sensors, read every HOUSE_CADENCE_MS (a failed read keeps the last); what each Player draws
 * with, read as often (a failed read shows nothing: an old "Up to date" would hide an outage); and
 * the paper profiles on the list, read once each time it opens. Null: not read yet.
 */
function useHouseLights(open: boolean): { rooms: RoomLightsView | null; drawn: DrawnView | null;
  profiles: PaperProfileChoice[] | null } {
  const loadRooms = useCallback(async (previous: RoomLightsView | null) => {
    const answer = await readRoomLights();
    return answer.ok ? answer.view : previous;
  }, []);
  const loadDrawn = useCallback(async () => {
    const answer = await readDrawn();
    return answer.ok ? answer.drawn : null;
  }, []);
  const { value: rooms } = usePolledRead(loadRooms, { cadenceMs: HOUSE_CADENCE_MS, skip: !open, initial: null as RoomLightsView | null });
  const { value: drawn } = usePolledRead(loadDrawn, { cadenceMs: HOUSE_CADENCE_MS, skip: !open, initial: null as DrawnView | null });
  const [profiles, setProfiles] = useState<PaperProfileChoice[] | null>(null);
  useEffect(() => {
    if (!open) return undefined;
    let current = true;
    void listPaperProfiles().then((result) => {
      if (current && result.ok) {
        setProfiles(result.view.paper_profiles.map(({ profile_sha256, recipe_id, name }) => ({ profile_sha256, recipe_id, name })));
      }
    });
    return () => { current = false; };
  }, [open]);
  return { rooms, drawn, profiles };
}

/**
 * One Frame's page (`#/wall/frames/<id>/<tab>`): every setting of one place on the wall, one
 * tab each. The header names the Frame, its way back to the Wall, its status as Central
 * serves it with since when (domain/frame-status.ts, the one chip), Find the cause where it needs a look, and the
 * Node and HDMI port that feed it. Why it does not show, and what to do, is that layer's to say (owner,
 * 2026-12-11, N3 = A): no tab repeats it. Overview is what comes next from its Node's queue, where it has one (decision 0067), what Central puts on it and why, "Set up this Frame" (by eye; while a step
 * is under way it is alone on the tab), and its Photos: one Fit board
 * row per Scene that shows photos here (follow-ups C1); Position is where the
 * picture sits on its screen as it hangs (one box: move, width and height, nudges), with the Frame's Position
 * History; Lighting is the room lights that fall on it, its mat and its paper, and whether its Player
 * draws with the house's lights as they are now, with the same History; Picture is
 * the contrast, colour temperature, gamma and matched light of the display that feeds it, with that display's History
 * (every kept and tried change, and Restore into the editor); Power is how
 * its display is turned off and on, with Test: turn off and Turn on; Hardware is which Node and HDMI port
 * feed it (bind, unbind), the Display reported there (with the display-changed
 * card), whether it shows videos and how its screen hangs (the turn).
 *
 * Position and Lighting share one live session (liveAdjustment.js, kept on the Frame), Picture has
 * its own (pictureSession.js, kept on the display). Each runs while one of its tabs is shown and
 * ends when they are left; moving between Position and Lighting keeps it. Leaving either tab with changes not kept asks first
 * (LeaveGuard: Keep, Revert or Stay); leaving the page reverts them, and the tab says so on the
 * next visit. Only the shown tab's content is mounted. The Frame's name is the page's heading
 * (the Wall route's `ownsHeading`).
 */
export function FramePage({ snapshot, refreshFailed, bootFacts, hosts, frameId, tab, onTab, focusRequest, onFocusDone }: FramePageProps) {
  const frames = ((snapshot as { inventory?: { frames?: Frame[] } } | null)?.inventory?.frames ?? []);
  const frame = frames.find((candidate) => candidate.id === frameId);
  const session = SESSION_TABS.includes(tab);
  const adjustment = useFrameAdjustment({ frameId, frame, open: session });
  // The Frame's lighting chooses among the house's room lights and paper profiles; its history names them.
  const { rooms, drawn, profiles } = useHouseLights(session && frame !== undefined);
  // The Frame's Why, read once for the page: the header's Resting, Overview's sentence, Power's line.
  const { read: why, refresh: rereadWhy } = useFrameWhy(frameId);
  // A tab shown reads Why again: what it says is as of now, not the last poll's.
  useEffect(() => { void rereadWhy(); }, [tab, rereadWhy]);
  const mutate = useMutate() as <T>(op: () => Promise<T>) => Promise<T>;
  // The everyday actions (decision 0036, slice 3): Home's list for this Frame, its request in progress, the toast.
  const held = snapshot as HomeHeld | null;
  const home = held?.home ?? null;
  const places = useMemo(() => framePlaces(home), [home]);
  const place = places.find((each) => each.frame_id === frameId);
  useFrameAsks(home === null ? null : places, held?.readAt ?? null);
  const pauseSeconds = usePauseSeconds(commands.readEverydayDefaults);
  const { toast, shown } = useNeverShowToast({ undo: commands.undoNeverShow, places, onChanged: () => {} });
  const onAsk = (action: WallAsk) => {
    if (place === undefined) return;
    void pressAction(place, action, commands, { pauseSeconds }).then((outcome) => {
      if (outcome.kind === "never-show") shown(outcome.added, place.name);
    });
  };
  const picture = usePictureSession({ frameId, open: tab === "picture" && frame !== undefined });
  const displaySetup = useDisplaySetup(frameId, tab === "picture" && frame !== undefined);
  // The Frame's setup by eye (decisions 0048, 0066): the Overview's tools, or the one step under way, alone.
  const setup = useFrameSetup(frameId, tab === "overview" && isBound(frame));
  useDarkPage(setup.following);
  // The shown tab's live session, if it has one: the one a tab change would leave.
  const guarded = session ? adjustment : tab === "picture" ? picture : null;
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  // A tab change that would leave a live session with changes not kept: asked first.
  const [leaving, setLeaving] = useState<Tab | null>(null);
  const choose = (next: Tab) => {
    const sameSession = session && SESSION_TABS.includes(next);
    if (guarded !== null && next !== tab && !sameSession && guarded.dirty) setLeaving(next);
    else onTab(next);
  };
  const leave = async (keep: boolean) => {
    const target = leaving;
    if (target === null || guarded === null) return;
    const left = keep ? await guarded.done() : (await guarded.revert(), true);
    setLeaving(null);
    if (left) onTab(target);
  };

  useEffect(() => {
    if (focusRequest === null || headingRef.current === null) return;
    headingRef.current.focus();
    onFocusDone();
  }, [focusRequest, frameId, onFocusDone]);

  const back = { text: "Wall", href: formatRoute({ section: "wall" }) };
  if (frame === undefined) {
    // A typed address may hold any text: the heading never echoes one that is no id.
    return (
      <EntityPage header={
        <EntityHeader title={routeIdName("Frame", frameId, { start: true })} level={1} headingRef={headingRef} back={back} />
      }>
        <EmptyState>{`${routeIdName("Frame", frameId, { start: true })}: This no longer exists.`}</EmptyState>
      </EntityPage>
    );
  }
  const walls = new Set(frames.map((candidate) => candidate.surface_id));
  // The Frame's status is Central's one answer (Home's read, domain/frame-status.ts), Resting
  // included: never worked out here.
  const status = frameHeader(held, refreshFailed, frameId);
  const unreached = status.cause !== null && frameStatusIn(held, frameId)?.word === "cant-tell" ? status.cause : null;
  const nodeHref = isBound(frame) ? piHref(snapshot, frame.device_id as string) : null;
  return (
    <EntityPage header={
      <FramePageHeader name={frame.name ?? UNKNOWN_FRAME} status={status} wall={walls.size > 1 ? frame.surface_id : null}
        fedBy={fedBy(snapshot, bootFacts, frame)}
        back={back} headingRef={headingRef}
        onRename={(next) => mutate(() => renameFrame(frameId, next)) as Promise<NameAnswer>}
        actions={place === undefined || place.status.setup !== null ? undefined : {
          frameId, onAsk,
          entries: frameActions(place, askOn(frameId), { stale: staleSince(held, refreshFailed) !== null, pauseSeconds }),
        }}
        ask={place === undefined ? undefined : (
          <FrameAskSlot ask={askOn(frameId)} place={place} onRetry={() => { const ask = askOn(frameId); if (ask !== undefined) onAsk(ask.action); }} />
        )}
        paused={place?.status.override?.kind === "pause" && place.status.word === "showing" ? tileLine(place, held?.readAt ?? null) : null}
        presented={place === undefined ? undefined : {
          status: place.status, presenting: place.presenting, stale: staleSince(held, refreshFailed) !== null,
          now: held?.readAt ?? null, shape: shapeOf(place.size_mm),
        }} />
    }>
      <LeaveGuard
        open={leaving !== null}
        busy={guarded?.busy ?? false}
        keepBlocked={guarded?.phase === "shown" ? null : "Keep is offered once the Frame presents your latest change."}
        onKeep={() => { void leave(true); }}
        onRevert={() => { void leave(false); }}
        onStay={() => setLeaving(null)}
      />
      <Tabs label="Frame settings" tabs={TABS} value={tab} onValueChange={(next) => choose(next as Tab)}>
        {unreached !== null && SETTING_TABS.includes(tab) && (
          <FrameNotReached at={unreached.at} name={frame.name ?? UNKNOWN_FRAME} />
        )}
        {tab === "overview" && setup.following && setup.view?.sitting != null && (
          <SittingStep sitting={setup.view.sitting} lights={setup.view.lights} busy={setup.busy}
            problem={setup.problem} onAnswer={setup.answer} onSay={setup.say} onStop={setup.stop} />
        )}
        {tab === "overview" && !setup.following && (
          <>
            {isBound(frame) && (
              <FrameQueueSection key={`${frameId}:queue`} snapshot={snapshot} frameId={frameId} frameName={frame.name ?? UNKNOWN_FRAME} />
            )}
            <FrameOverview snapshot={snapshot} frameId={frameId} frameName={frame.name ?? UNKNOWN_FRAME} why={why} />
            {isBound(frame) && (
              <FrameSetup name={frame.name ?? UNKNOWN_FRAME} view={setup.view} busy={setup.busy} problem={setup.problem} ended={setup.ended}
                now={(snapshot as { readAt?: number } | null)?.readAt ?? null}
                onOpen={setup.open} onCarryOn={setup.carryOn} onHold={setup.hold} onLightChange={setup.onLightChange} />
            )}
            <FramePhotos key={`${frameId}:photos`} snapshot={snapshot} frameId={frameId} />
          </>
        )}
        {tab === "position" && (
          <FramePosition adjustment={adjustment} size={frame.screen_px ?? null} displayMm={frame.display_mm ?? null}
            nodeHref={nodeHref} turn={frame.turn ?? 0} bound={isBound(frame)}
            hardwareHref={formatRoute({ section: "wall", id: frameId, tab: "hardware" })}
            readiness={frame.readiness}
            whatFits={(
              <FrameDraftFit snapshot={snapshot} frameId={frameId}
                calibration={{ revision: frame.calibration?.revision ?? 1, fit: adjustment.draft.fit }} />
            )} />
        )}
        {tab === "lighting" && (
          <FrameLightingTab adjustment={adjustment} nodeHref={nodeHref} rooms={rooms} profiles={profiles}
            colourOf={(id) => {
              const line = rooms?.lights.find((each) => each.id === id)?.colour;
              return line === undefined ? null : colourLineSaid(line, colourSensorNames(rooms), (at) => sinceTime(at));
            }}
            drawn={isBound(frame) && drawn !== null
              ? <DrawnLine drawn={drawnOf(drawn.players, frame.device_id as string)} /> : undefined} />
        )}
        {session && (
          // The Frame's Position history (its fit and its lighting), with Restore into the draft.
          <PositionHistory key={`${frameId}:position-history`} frameId={frameId} adjustment={adjustment}
            size={screenSize(frame)}
            hardwareHref={formatRoute({ section: "wall", id: frameId, tab: "hardware" })}
            roomNames={lightNames(rooms)}
            profiles={profiles ?? []} />
        )}
        {tab === "picture" && (
          <>
            <FramePicture frameId={frameId} frameName={frame.name ?? UNKNOWN_FRAME} session={picture} setup={displaySetup.setup}
              onSetupChanged={() => { void displaySetup.refresh(); }}
              otherFrames={frames.filter((other) => other.id !== frameId).map((other) => other.id)} />
            {/* The display's input on both tabs (decision 0022 R10): Power's own row. */}
            <FrameInput key={`${frameId}:input`} frameId={frameId} />
            {/* The display's picture history, with Restore into the editor (configuration snapshots). */}
            {picture.view?.display_id != null && (
              <PictureHistory key={`${frameId}:history:${picture.view.display_id}`} displayId={picture.view.display_id}
                session={picture} />
            )}
          </>
        )}
        {tab === "power" && (
          <FramePower key={`${frameId}:power`} frameId={frameId} why={why}
            readAt={(snapshot as { readAt?: number } | null)?.readAt ?? null} />
        )}
        {tab === "hardware" && (
          <>
            <BindingFacet key={frameId} snapshot={snapshot} bootFacts={bootFacts} hosts={hosts} frameId={frameId}
              onTab={(next: string) => choose(next as Tab)} />
            <FrameDisplay key={`${frameId}:display`} frameId={frameId} />
            <FrameFacts key={`${frameId}:facts`} frame={frame} />
            <FrameTurn key={`${frameId}:turn`} frameId={frameId} turn={frame.turn ?? 0}
              generation={frame.generation ?? 0} />
          </>
        )}
      </Tabs>
      {toast !== null && (
        <UndoToast key={toast.key} message={toast.message} onUndo={toast.onUndo} onExpire={toast.onExpire} seconds={toast.seconds} />
      )}
    </EntityPage>
  );
}
