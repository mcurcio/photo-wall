import { useCallback, useEffect, useRef, useState } from "react";

import type { PiWrites } from "../domain/equipment";
import { ACTION_WORDS } from "../domain/frame-status";
import { PortRow, portViews, useIdentify } from "../domain/hdmi-port";
import { HostHealthPanel, hostVerdict, type HostsRead } from "../domain/host-health";
import { type AskReboot, type PiAsk, PiProgress } from "../domain/pi-actions";
import { piAsks, usePiAsks } from "../domain/pi-asks";
import {
  DISCONNECT_ALL, DisconnectAllDialog, type DisconnectAllRequest, disconnectAllRequest, RETIRE, RETIRE_LATER,
  RetireDialog,
} from "../domain/pi-equipment";
import { PiHeader } from "../domain/pi-header";
import { PiConnection } from "../domain/pi-link";
import { PiNode } from "../domain/pi-node";
import { layersOf, PiPlayer } from "../domain/pi-player";
import { PiSoftware, piVersion } from "../domain/pi-software";
import { newestReboot } from "../domain/reboot";
import { readDrawn, readRefusedReports, readRoomLights, removeSensor, saveSensor } from "../domain/room-lights/api";
import { drawnOf, newId, piSensor, refusalWords, refusedOfPi, sensorOfPi } from "../domain/room-lights/model";
import { PiLight } from "../domain/room-lights/pi-light";
import type { DrawnView, RefusedReportsView, ReleasesView, RoomLightsView, SensorView } from "../generated/contract";
import { judgeHost } from "../hostHealth.js";
import { useNodeDevice } from "../nodeRead.js";
import { EntityHeader } from "../patterns/entity-header";
import { EmptyState, EntityPage } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import { useSaveNote } from "../patterns/save-dialog";
import { BOOT_FACTS_UNAVAILABLE, playersByDevice } from "../players.js";
import { usePolledRead } from "../polledRead.js";
import { formatRoute, routeIdName } from "../routes.js";
import { sinceTime } from "../timeWords.js";
import { Button } from "../ui/button";
import { HeadingLevel, Section } from "../ui/section";
import { Stack } from "../ui/stack";

/** How often the Pi's light is read again while the page is shown. */
const LIGHT_CADENCE_MS = 5000;

/** What the HDMI ports section says before the photo app has reported any. */
const NO_PORTS_YET = "The photo app has not reported its HDMI ports yet. It does once the Pi has started.";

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
  /** Everything the page writes to the Pi's equipment (equipmentApi.js `equipmentWrites`, handed in). */
  writes: PiWrites;
  /** The Releases read (`useReleaseRead`) as it is, and whether its last read failed, handed in by `PiRoute`. */
  releases: { read: ReleasesView | null; failed: boolean };
}

/** The snapshot's Frames, as far as this page names them. */
type FramesSnapshot = { inventory?: { frames?: readonly { id: string; name?: string | null }[] } } | null;

/**
 * One Pi's page (`#/hardware/<device-id>`), everything done to one Pi: the Pi
 * header (its name as the page's heading, its host verdict, its standing, the Frames it feeds, and
 * Reboot the Pi while the Node says which start it is on: Home's flow and the console's one store of asks, domain/pi-asks.ts), the ask in
 * progress, then Node (whether Central reaches it, its health, its start and its newest reboot),
 * Player (its state, and Restart Player, with or without Frames), HDMI ports (each port read-only for its binding:
 * a binding changes on the Frame page), Health, Light, Software, Connection and the Danger
 * zone (Disconnect every Frame while it feeds one, else Retire). Node records are read only here,
 * never for a retired Pi. Each section sits behind its own error boundary.
 */
export function PiPage({ deviceId, snapshot, bootFacts, hosts, refresh, askReboot, writes, releases }: PiPageProps) {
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
  const retireRef = useRef<HTMLButtonElement | null>(null);
  const disconnectRef = useRef<HTMLButtonElement | null>(null);
  const [retiring, setRetiring] = useState(false);
  const [disconnecting, setDisconnecting] = useState<DisconnectAllRequest | null>(null);
  const enrolled = row !== null && !retired && row.player !== null;
  const { value: light, refresh: rereadLight } = useLightRead(enrolled);
  const { note: lightNote, settle } = useSaveNote(rereadLight);
  const { note: done, say } = useSaveNote(refresh);
  const identifier = useIdentify({ writes, refresh });

  if (row === null) {
    const unknown = routeIdName("Pi", deviceId, { start: true });
    return (
      <EntityPage header={
        <EntityHeader title={unknown} level={1} headingRef={nameRef}
          back={{ text: "All Pis", href: formatRoute({ section: "hardware" }) }} />
      }>
        <EmptyState>
          {`${unknown} is not known to Central.`}
          {bootFacts?.loaded ? "" : " Boot records are not read yet."}
        </EmptyState>
      </EntityPage>
    );
  }
  const player = row.player as { id: string } | null;
  const ports = player === null || retired ? [] : portViews(snapshot, bootFacts, player.id);
  const fed = ports.flatMap((view) => (view.frame === null ? [] : [view.frame]));
  const named = new Map(((snapshot as FramesSnapshot)?.inventory?.frames ?? [])
    .map((frame) => [frame.id, frame.name ?? frame.id] as const));
  const mine = asks.filter((ask) => ask.deviceId === deviceId);
  const asking = mine.some((ask) => ask.phase !== "ended");
  const ask = (kind: PiAsk["kind"]) => piAsks.begin({
    kind, deviceId, playerId: player?.id ?? null, pi: row.name,
    frameIds: row.frames.map((frame) => frame.frameId),
    frameNames: row.frames.map((frame) => named.get(frame.frameId) ?? frame.frameId),
  });
  const layers = hosts === null ? null : layersOf(hosts, deviceId);
  const newest = newestReboot(node.read);
  // A reboot names the start of the Node it ends: one that states none is not offered it, and the
  // Node section says why.
  const actions = retired || layers === null || layers.node.boot === null ? undefined : (
      <Button disabled={asking} onClick={() => ask("reboot-pi")}>{ACTION_WORDS["reboot-pi"]}</Button>
  );
  const feeds = player !== null && !retired && row.frames.length > 0;
  // The Pi's name is the page's h1, so its sections' titles are h2 (ui/section `HeadingLevel`).
  return (
    <HeadingLevel level={2}>
      <EntityPage header={
        <PiHeader row={row} headingRef={nameRef} actions={actions} feeds={fed}
          verdict={retired || hosts === null ? null : hostVerdict(judgeHost(hosts, deviceId).health)}>
          {bootFacts?.unavailable && <Note>{`${BOOT_FACTS_UNAVAILABLE}; serials may be out of date.`}</Note>}
        </PiHeader>
      }>
        {mine.map((held) => (
          <PiProgress key={held.requestId} ask={{ ...held, pi: row.name }} askReboot={askReboot} piHref={null}
            onChanged={changed} onRetry={retry} onClose={close} />
        ))}
        {done !== null && <Note live>{done}</Note>}
        {!retired && hosts !== null && (
          <Section title="Node" resetKey={(hosts.read as { read_at?: number } | null)?.read_at}>
            <PiNode layers={layers} reboot={newest} rebootShown={mine.some((held) => held.requestId === newest?.request_id)} />
          </Section>
        )}
        {!retired && hosts !== null && (
          <Section title="Player" resetKey={(hosts.read as { read_at?: number } | null)?.read_at}>
            <PiPlayer layers={layers} busy={asking} onRestart={() => ask("restart-app")} />
          </Section>
        )}
        {!retired && (
          <Section title="HDMI ports" resetKey={(snapshot as { at?: unknown } | null)?.at}>
            {ports.length === 0 ? <Note>{NO_PORTS_YET}</Note> : (
              <Stack>
                {ports.map((view) => (
                  <PortRow key={view.outputId} view={view} busy={identifier.busy}
                    identified={identifier.said?.outputId === view.outputId ? identifier.said : null}
                    onIdentify={() => { if (player !== null) void identifier.identify(player.id, view.outputId); }} />
                ))}
              </Stack>
            )}
          </Section>
        )}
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
        {enrolled && player !== null && (
          <Section title="Software" resetKey={node.readAt}>
            <PiSoftware version={piVersion(releases.read, player.id)} releases={releases} node={node}
              snapshot={snapshot} playerId={player.id} hosts={hosts} deviceId={deviceId} />
          </Section>
        )}
        <Section title="Connection" resetKey={node.readAt}>
          <PiConnection deviceId={deviceId} hosts={hosts} node={node} snapshot={snapshot} playerId={player?.id ?? null}
            retired={retired} row={row} />
        </Section>
        {player !== null && !retired && (
          <Section title="Danger zone">
            {feeds ? (
              <Stack>
                <p>
                  <Button ref={disconnectRef}
                    onClick={() => setDisconnecting(disconnectAllRequest(snapshot, bootFacts, player.id))}>
                    {DISCONNECT_ALL}
                  </Button>
                </p>
                <Note>{RETIRE_LATER}</Note>
              </Stack>
            ) : (
              <p><Button ref={retireRef} onClick={() => setRetiring(true)}>{RETIRE}</Button></p>
            )}
          </Section>
        )}
        {retiring && player !== null && (
          <RetireDialog pi={row.name} handle={row.handle} playerId={player.id}
            ports={ports.map((view) => view.port)} writes={writes} refresh={refresh}
            finalFocus={() => nameRef.current}
            onClose={(taken) => {
              setRetiring(false);
              if (taken) say(`${row.name} is retired.`);
            }} />
        )}
        {disconnecting !== null && (
          <DisconnectAllDialog request={disconnecting} writes={writes} refresh={refresh}
            finalFocus={() => retireRef.current ?? disconnectRef.current}
            onClose={() => setDisconnecting(null)} />
        )}
      </EntityPage>
    </HeadingLevel>
  );
}
