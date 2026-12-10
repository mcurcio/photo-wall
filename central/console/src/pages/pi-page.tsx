import { useCallback, useEffect, useRef } from "react";

import { retireRequest, useConfirm } from "../ConfirmAction.jsx";
import { frameLinks } from "../domain/frame-links";
import { ACTION_WORDS, frameStatusIn } from "../domain/frame-status";
import { HostHealthPanel, hostVerdict, type HostsRead } from "../domain/host-health";
import { type AskReboot, type PiAsk, PiProgress, RebootHistory } from "../domain/pi-actions";
import { piAsks, usePiAsks } from "../domain/pi-asks";
import { PiHeader } from "../domain/pi-header";
import type { RebootRecord } from "../domain/reboot";
import { PiLink } from "../domain/pi-link";
import { readDrawn, readRefusedReports, readRoomLights, removeSensor, saveSensor } from "../domain/room-lights/api";
import { drawnOf, newId, piSensor, refusalWords, refusedOfPi, sensorOfPi } from "../domain/room-lights/model";
import { PiLight } from "../domain/room-lights/pi-light";
import type { DrawnView, RefusedReportsView, RoomLightsView, SensorView } from "../generated/contract";
import { judgeHost } from "../hostHealth.js";
import { nodeUnknown, useNodeDevice } from "../nodeRead.js";
import { EmptyState, EntityPage } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import { OwnerLinks } from "../patterns/link-to-owner";
import { useSaveNote } from "../patterns/save-dialog";
import { BOOT_FACTS_UNAVAILABLE, playersByDevice } from "../players.js";
import { usePolledRead } from "../polledRead.js";
import { formatRoute, routeIdName } from "../routes.js";
import { sinceTime } from "../timeWords.js";
import { Button } from "../ui/button";
import { Section } from "../ui/section";

/** How often the Pi's light is read again while the page is shown. */
const LIGHT_CADENCE_MS = 5000;

type LightRead = {
  rooms: RoomLightsView | null; drawn: DrawnView | null; refused: RefusedReportsView | null; failed: boolean;
};

/** The house's lights, what each Pi draws with and the one refusal log, read every LIGHT_CADENCE_MS
 * while `open` (a failed read keeps the last and says so). */
function useLightRead(open: boolean) {
  const load = useCallback(async (previous: LightRead): Promise<LightRead> => {
    const [rooms, drawn, refused] = await Promise.all([readRoomLights(), readDrawn(), readRefusedReports()]);
    return {
      rooms: rooms.ok ? rooms.view : previous.rooms,
      drawn: drawn.ok ? drawn.drawn : previous.drawn,
      refused: refused.ok ? refused.refused : previous.refused,
      failed: !rooms.ok || !drawn.ok || !refused.ok,
    };
  }, []);
  return usePolledRead(load, { cadenceMs: LIGHT_CADENCE_MS, skip: !open,
    initial: { rooms: null, drawn: null, refused: null, failed: false } as LightRead });
}

export interface PiPageProps {
  deviceId: string;
  snapshot: object | null;
  bootFacts: { unavailable?: boolean; loaded?: boolean; devices?: Map<string, object> } | null;
  /** The shell's fleet host read; null while it is skipped (sign-in not confirmed): no Health. */
  hosts: HostsRead | null;
  /** Read the snapshot again now (the shell's `refresh`). */
  refresh: () => Promise<unknown>;
  /** Ask the Pi to reboot through the fleet's one send path (fleetCommands.js `askReboot`, handed in). */
  askReboot: AskReboot;
}

/** The snapshot's Frames, as far as this page names them. */
type FramesSnapshot = { inventory?: { frames?: readonly { id: string; name?: string | null }[] } } | null;

/**
 * One Pi's page (`#/hardware/<device-id>`; console by domain § Fleet): the Pi header with its host
 * verdict and what can be asked of it (Restart app, Reboot the Pi: Home's flow and the console's
 * one store of asks, domain/pi-asks.ts), the ask in progress, then Health (from the shell's fleet
 * host read), Light (whether it draws with the house's lights as they are now, and the light
 * Sensor wired to it), Reboots (every reboot Central recorded), Link and sessions (the fleet host
 * read) and the Danger zone (Retire). Its bound Frames are links to their Binding on the Wall: a
 * Bound Pi is retired only after it is unbound there. Node records are read only here and on the
 * Pi's Software page, never for a retired Pi. Each section sits behind its own error boundary.
 */
export function PiPage({ deviceId, snapshot, bootFacts, hosts, refresh, askReboot }: PiPageProps) {
  const row = playersByDevice(snapshot, bootFacts as never).find((candidate) => candidate.deviceId === deviceId)
    ?? null;
  const retired = row?.standing === "retired";
  const node = useNodeDevice(deviceId, { skip: row === null || retired });
  // One ask per Pi across the console: Home's and this page's are the same store.
  const asks = usePiAsks();
  // A reboot whose dialog was left open is not a request: it goes when this page does.
  useEffect(() => () => piAsks.dropUnsent(), []);
  const { refresh: rereadNode } = node;
  const changed = useCallback(() => {
    void refresh().catch(() => {});
    void rereadNode();
  }, [refresh, rereadNode]);
  const close = useCallback((done: PiAsk) => piAsks.close(done.requestId), []);
  const retry = useCallback((failed: PiAsk) => piAsks.retry(failed.requestId), []);
  const nameRef = useRef<HTMLHeadingElement | null>(null);
  const focusName = () => nameRef.current?.focus();
  const { open, confirmation } = useConfirm(focusName, focusName);
  const enrolled = row !== null && !retired && row.player !== null;
  const { value: light, refresh: rereadLight } = useLightRead(enrolled);
  const { note: lightNote, settle } = useSaveNote(rereadLight);

  if (row === null) {
    return (
      <EntityPage header={null}>
        <EmptyState>
          {`${routeIdName("Pi", deviceId, { start: true })} is not known to Central.`}
          {bootFacts?.loaded ? "" : " Boot records are not read yet."}
        </EmptyState>
        <p><a href={formatRoute({ section: "hardware" })}>All Pis</a></p>
      </EntityPage>
    );
  }
  const player = row.player as { id: string } | null;
  const frames = frameLinks(row.frames);
  const named = new Map(((snapshot as FramesSnapshot)?.inventory?.frames ?? [])
    .map((frame) => [frame.id, frame.name ?? frame.id] as const));
  const mine = asks.filter((ask) => ask.deviceId === deviceId);
  const asking = mine.some((ask) => ask.phase !== "ended");
  const ask = (kind: PiAsk["kind"]) => piAsks.begin({
    kind, deviceId, playerId: player?.id ?? null, pi: row.name,
    frameIds: row.frames.map((frame) => frame.frameId),
    frameNames: row.frames.map((frame) => named.get(frame.frameId) ?? frame.frameId),
  });
  const actions = retired ? undefined : (
    <>
      {player !== null && row.frames.length > 0 && (
        <Button disabled={asking} onClick={() => ask("restart-app")}>{ACTION_WORDS["restart-app"]}</Button>
      )}
      <Button disabled={asking} onClick={() => ask("reboot-pi")}>{ACTION_WORDS["reboot-pi"]}</Button>
    </>
  );
  return (
    <EntityPage header={
      <PiHeader row={row} on="hardware" headingRef={nameRef} actions={actions}
        verdict={retired || hosts === null ? null : hostVerdict(judgeHost(hosts, deviceId).health)}>
        {bootFacts?.unavailable && <Note>{`${BOOT_FACTS_UNAVAILABLE}; serials may be out of date.`}</Note>}
        <OwnerLinks label="Bound Frames:" links={frames} />
      </PiHeader>
    }>
      {mine.map((held) => (
        <PiProgress key={held.requestId} ask={held} askReboot={askReboot} piHref={null}
          statuses={held.frameIds.map((frameId) => frameStatusIn(snapshot as never, frameId))}
          onChanged={changed} onRetry={retry} onClose={close} />
      ))}
      {!retired && hosts !== null && (
        <Section title="Health" resetKey={(hosts.read as { read_at?: number } | null)?.read_at}>
          <HostHealthPanel hosts={hosts} deviceId={deviceId} />
        </Section>
      )}
      {enrolled && player !== null && (
        <Section title="Light">
          <PiLight key={player.id} sensor={light.rooms === null ? undefined : sensorOfPi(light.rooms.sensors, player.id)}
            drawn={light.drawn === null ? undefined : drawnOf(light.drawn.players, player.id)}
            refused={light.refused === null ? [] : refusedOfPi(light.refused.refused, player.id)}
            since={(at) => sinceTime(at)} unread={light.failed}
            note={lightNote}
            onSaveSensor={async (name) => {
              const sensors = light.rooms?.sensors ?? [];
              const known = sensorOfPi(sensors, player.id);
              const target = known !== undefined ? { id: known.id } : newId(name, sensors.map((each) => each.id));
              if ("problem" in target) return target.problem;
              return settle(saveSensor(target.id, piSensor(name, player.id)), `Saved ${name}.`,
                (answer) => refusalWords("Not saved", answer.error));
            }}
            onRemoveSensor={(sensor: SensorView) => settle(removeSensor(sensor.id), `Removed ${sensor.sensor.name}.`,
              (answer) => refusalWords("Not removed", answer.error))} />
        </Section>
      )}
      {!retired && (
        <RebootHistory records={(node.read as { reboot_commands?: RebootRecord[] } | null)?.reboot_commands ?? null}
          unread={node.read === null ? nodeUnknown(node) : null} busy={node.read === null && node.error === null} />
      )}
      <Section title="Link and sessions" resetKey={node.readAt}>
        <PiLink deviceId={deviceId} hosts={hosts} node={node} snapshot={snapshot} playerId={player?.id ?? null} retired={retired} />
      </Section>
      {player !== null && row.standing === "unbound" && (
        <Section title="Danger zone">
          <Button aria-label={`Retire player ${player.id}`}
            onClick={(event) => open(event, retireRequest(snapshot as never, bootFacts, player.id))}>
            Retire player
          </Button>
        </Section>
      )}
      {player !== null && row.standing === "bound" && (
        <Section title="Danger zone">
          <EmptyState>Retire is offered once this Pi drives no Frame. Unbind it from each Frame first:</EmptyState>
          <OwnerLinks links={frames} />
        </Section>
      )}
      {confirmation("")}
    </EntityPage>
  );
}
