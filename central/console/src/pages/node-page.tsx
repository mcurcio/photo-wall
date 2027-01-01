import { useCallback, useEffect, useRef, useState } from "react";

import type { PiWrites } from "../domain/equipment";
import { cantTellSince } from "../domain/hardware-list";
import { type HostsRead, hostsNow, servedNode } from "../domain/hosts-read";
import {
  DISCONNECT_ALL, DisconnectAllDialog, type DisconnectAllRequest, disconnectAllRequest, RETIRE, RETIRE_LATER,
  RetireDialog,
} from "../domain/node-equipment";
import { NodeHeader } from "../domain/node-header";
import { NameNode } from "../domain/node-name";
import { type BootClaim, NodeIdentity, NodeLayer, REBOOT_NODE } from "../domain/node-layer";
import { type NodeRow, nodeRows } from "../domain/nodes";
import { type AskReboot, type PiAsk, PiProgress, type RebootWords } from "../domain/pi-actions";
import { piAsks, usePiAsks } from "../domain/pi-asks";
import { type EnrolledPlayer, PlayerLayer } from "../domain/player-layer";
import { PortLayer } from "../domain/port-layer";
import { onAnOlderRelease } from "../domain/node-words";
import { partAnchor } from "../domain/layer-words";
import { InstallDialog, type SendInstall } from "../domain/releases/install-dialog";
import { nodeUpdate } from "../domain/releases/model";
import { readinessFailure } from "../domain/readiness-words";
import { newestReboot } from "../domain/reboot";
import { readDrawn, readRefusedReports, readRoomLights, removeSensor, saveSensor } from "../domain/room-lights/api";
import { drawnOf, newId, piSensor, refusalWords, refusedOfPi, sensorOfPi } from "../domain/room-lights/model";
import { NodeLight } from "../domain/room-lights/node-light";
import type { DrawnView, PortLayerView, RefusedReportsView, ReleasesView, ReleaseView, RoomLightsView, SensorView } from "../generated/contract";
import { interruptionFor, portName } from "../health.js";
import { useNodeDevice } from "../nodeRead.js";
import { NodeLogSection } from "./node-log-section";
import { OwnShowSection } from "./own-show-section";
import { EmptyState, EntityPage, PageEnd } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import { LayerStatus } from "../patterns/layer-status";
import { useSaveNote } from "../patterns/save-dialog";
import { RETIRED_NOT_READ } from "../players.js";
import { usePolledRead } from "../polledRead.js";
import { formatRoute, isPlainClick } from "../routes.js";
import { sinceTime } from "../timeWords.js";
import { Button } from "../ui/button";
import { Disclosure } from "../ui/disclosure";
import { Boundary, HeadingLevel, Section } from "../ui/section";
import { Buttons, Stack } from "../ui/stack";

/** How often the house's lights are read again while the page is shown. */
const LIGHT_CADENCE_MS = 5000;

const NO_PORTS_YET = "It has not reported its HDMI ports yet. It does once it has started.";

const NO_ANSWER = "Central did not answer.";

const REBOOT_WORDS: RebootWords = {
  action: REBOOT_NODE,
  cost: (frames) => (frames.length > 0
    ? `Every Frame it feeds goes dark for a few minutes: ${frames.join(", ")}. It cannot be taken back.`
    : "It takes a few minutes. It cannot be taken back."),
};

type LightRead = {
  rooms: RoomLightsView | null; drawn: DrawnView | null; refused: RefusedReportsView | null; failed: boolean;
};

/** The house's lights, what each Player draws with and the one refusal log, read every LIGHT_CADENCE_MS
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

export interface NodePageProps {
  deviceId: string;
  /** The part its address names (routes.js `Part`): the page opens there. */
  part?: string;
  snapshot: object | null;
  bootFacts: object | null;
  /** The shell's fleet host read; null while it is skipped (sign-in not confirmed). */
  hosts: HostsRead | null;
  /** Read the snapshot again now (the shell's `refresh`). */
  refresh: () => Promise<unknown>;
  /** Ask the Node to reboot through the fleet's one send path (fleetCommands.js `askReboot`, handed in). */
  askReboot: AskReboot;
  /** Everything the page writes to the Node's equipment (equipmentApi.js `equipmentWrites`, handed in). */
  writes: PiWrites;
  /** The Releases read: its answer (null until one arrives), and read again now. */
  releases: { read: ReleasesView | null; error: object | null; refresh: () => Promise<void> };
  /** Install a release on the Node (releases.js `sendInstall`, handed in). */
  install: SendInstall;
}

/**
 * One Node's page (`#/hardware/<device-id>[/<part>]`; design language T3): its layers, each in its own words with
 * its one fix beside it (the Node, its Player, each HDMI port with the Display on it), the light Sensor
 * wired to it, and the Danger zone (Disconnect every Frame while it feeds one, else Retire). A word
 * stands once, in its own layer's section; each section fails alone. With Central away every layer reads
 * Can't tell; Central's own records (Frame links, the Sensor, the Danger zone) stay.
 */
export function NodePage({ deviceId, part, snapshot, bootFacts, hosts, refresh, askReboot, writes, releases, install }: NodePageProps) {
  const now = hostsNow(hosts);
  const row = nodeRows(snapshot, bootFacts, now).find((candidate) => candidate.deviceId === deviceId) ?? null;
  if (row === null || now.state === "loading") {
    const name = row?.name ?? "Node";
    return (
      <HeadingLevel level={2}>
        <EntityPage header={<NodeHeader name={name} />}>
          {now.state === "read" ? <EmptyState>This Node is not known to Central.</EmptyState>
            : now.state === "away" ? <Note live>{NO_ANSWER}</Note>
              : LOADING.map((title) => <LayerStatus key={title} title={title} chips={[]} loading />)}
        </EntityPage>
      </HeadingLevel>
    );
  }
  return (
    <KnownNode row={row} part={part} now={now} snapshot={snapshot} hosts={hosts} refresh={refresh} askReboot={askReboot}
      writes={writes} releases={releases} install={install} />
  );
}

/** Moves the window to `part`'s heading and gives it the focus. One the page does not draw: the page's top. */
function land(part: string): void {
  const heading = document.getElementById(partAnchor(part));
  if (heading === null) {
    window.scrollTo(0, 0);
    return;
  }
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  heading.scrollIntoView({ behavior: still ? "instant" : "smooth", block: "start" });
  heading.focus({ preventScroll: true });
}

/**
 * Moves the page to `part`'s heading and focuses it, once per visit, after the Node's layers have been read
 * (`ready`): a later read never moves it. Another part is another visit, and so is a link on this page
 * to the part it was opened at, which changes no address.
 */
export function useLanding(part: string | undefined, ready: boolean): void {
  const landed = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (part === undefined) landed.current = undefined;
    if (part === undefined || !ready) return;
    if (landed.current !== part) {
      landed.current = part;
      land(part);
    }
    const again = (event: MouseEvent) => {
      const link = event.target instanceof Element ? event.target.closest("a") : null;
      if (link !== null && link.hash === window.location.hash && isPlainClick(event)) land(part);
    };
    document.addEventListener("click", again);
    return () => document.removeEventListener("click", again);
  }, [part, ready]);
}

const LOADING = ["Node", "Player", portName("HDMI-A-1")] as const;

interface KnownNodeProps extends Omit<NodePageProps, "deviceId" | "bootFacts"> {
  row: NodeRow;
  now: Exclude<ReturnType<typeof hostsNow>, { state: "loading" }>;
}

function KnownNode({ snapshot, refresh, askReboot, writes, releases, install, row, part, now, hosts }: KnownNodeProps) {
  const { deviceId, retired } = row;
  const device = useNodeDevice(deviceId, { skip: retired });
  const nameRef = useRef<HTMLHeadingElement | null>(null);
  // What was asked outlives the page: it is kept outside it.
  const asks = usePiAsks();
  // A reboot whose dialog was left open is not a request: it goes when this page does.
  useEffect(() => () => piAsks.dropUnsent(), []);
  const { refresh: rereadNode } = device;
  const rereadHosts = hosts?.refresh;
  const changed = useCallback(() => {
    void refresh().catch(() => {});
    void rereadNode();
    void rereadHosts?.();
  }, [refresh, rereadNode, rereadHosts]);
  const close = useCallback((done: PiAsk) => piAsks.close(done.requestId), []);
  const retry = useCallback((failed: PiAsk) => piAsks.retry(failed.requestId), []);
  const { note: done, say } = useSaveNote(refresh);
  const update = nodeUpdate(releases.read, deviceId, row.layers?.node.version ?? null);
  const [installing, setInstalling] = useState<ReleaseView | null>(null);
  const { refresh: rereadReleases } = releases;
  const named = async (name: string | null) => {
    const answer = await writes.name(deviceId, name);
    changed();
    void rereadReleases();
    return answer;
  };

  const away = now.state === "away";
  useLanding(part, now.state === "read" || row.layers !== null);
  const readAt = now.last?.read_at ?? null;
  const playerHref = formatRoute({ section: "hardware", id: deviceId, part: "player" });
  // HDMI ports by their number; the last one begins the page's end.
  const ports = [...(row.layers?.ports ?? [])].sort((a, b) => a.output_id.localeCompare(b.output_id));
  const port = (each: PortLayerView) => (
    <Port key={each.output_id} port={each} row={row} snapshot={snapshot} now={readAt} away={away} playerHref={playerHref} />
  );
  const player = row.record.player as EnrolledPlayer | null;
  const enrolled = player !== null && !retired;
  const light = useLightRead(enrolled);
  const frames = [...row.feeds.values()];
  const mine = asks.filter((ask) => ask.deviceId === deviceId);
  const newest = newestReboot(device.read);
  // Also one asked elsewhere: on another page, by another person or by an Install.
  const asking = mine.some((ask) => ask.phase !== "ended") || newest?.state === "in_progress";
  const words: RebootWords = { ...REBOOT_WORDS, untold: row.layers !== null && onAnOlderRelease(row.layers.node) };
  const ask = (kind: PiAsk["kind"]) => piAsks.begin({
    kind, deviceId, pi: row.record.name, frameIds: frames.map((frame) => frame.id), frameNames: frames.map((frame) => frame.name),
  });
  const progress = (kind: PiAsk["kind"]) => mine.filter((held) => held.kind === kind).map((held) => (
    <PiProgress key={held.requestId} ask={{ ...held, pi: row.name }} askReboot={askReboot} words={words}
      onChanged={changed} onRetry={retry} onClose={close} />
  ));
  const [offer] = (device.read as { boot_claims?: BootClaim[] } | null)?.boot_claims ?? [];
  return (
    <HeadingLevel level={2}>
      <EntityPage header={
        <NodeHeader name={row.name} headingRef={nameRef} retired={retired ? row.record.standingLabel : null}
          actions={retired ? undefined : <NameNode name={row.name} given={row.givenName} onSave={named} />}>
          {away && !retired && <Note live>{cantTellSince(now) ?? NO_ANSWER}</Note>}
        </NodeHeader>
      }>
        {done !== null && <Note live>{done}</Note>}
        {installing !== null && update !== null && (
          <InstallDialog node={{ serial: update.serial, name: row.name }} release={installing} send={install}
            onClose={() => setInstalling(null)} onSent={() => { changed(); void rereadReleases(); }} />
        )}
        {retired ? (
          <>
            <Note>{RETIRED_NOT_READ}</Note>
            <Disclosure summary="Details"><NodeIdentity serial={row.record.serial} deviceId={deviceId} /></Disclosure>
          </>
        ) : (
          <>
            <Boundary resetKey={readAt}>
              <NodeLayer needs={row.needs} now={readAt} away={away} busy={asking} layers={row.layers}
                records={{ serial: row.record.serial, deviceId, node: servedNode(now.last, deviceId), offer: offer ?? null }}
                update={update} releasesUnread={releases.error !== null} onInstall={setInstalling}
                reboot={newest} rebootShown={mine.some((held) => held.requestId === newest?.request_id)}
                onReboot={() => ask("reboot-node")}>
                {progress("reboot-node")}
              </NodeLayer>
            </Boundary>
            <Boundary resetKey={readAt}>
              <PlayerLayer needs={row.needs} now={readAt} away={away} busy={asking} layers={row.layers} onRestart={() => ask("restart-player")} enrolled={player}
                nodeHref={formatRoute({ section: "hardware", id: deviceId, part: "node" })}
                drawn={light.value.drawn === null ? undefined : drawnOf(light.value.drawn.players, deviceId)}
                readAt={(snapshot as { inventory?: { read_at?: number } } | null)?.inventory?.read_at ?? null}>
                {progress("restart-player")}
              </PlayerLayer>
            </Boundary>
            {ports.slice(0, -1).map(port)}
          </>
        )}
        <PageEnd room={part !== undefined}>
          {!retired && (ports.length > 0 ? ports.slice(-1).map(port)
            : <Section title="HDMI ports" frame="plain"><Note>{NO_PORTS_YET}</Note></Section>)}
          {enrolled && <LightSensor key={deviceId} deviceId={deviceId} read={light} />}
          {enrolled && <OwnShowSection key={`own ${deviceId}`} deviceId={deviceId} snapshot={snapshot} feeding={frames.length > 0} />}
          {!retired && <NodeLogSection deviceId={deviceId} />}
          <DangerZone row={row} snapshot={snapshot} writes={writes} refresh={refresh} onDone={say}
            finalFocus={() => nameRef.current} />
        </PageEnd>
      </EntityPage>
    </HeadingLevel>
  );
}

interface PortProps {
  port: PortLayerView;
  row: NodeRow;
  snapshot: object | null;
  now: number | null;
  away: boolean;
  playerHref: string;
}

/** One HDMI port, a section of its own, with the Display on it inside and what Central knows of the Frame it feeds. */
function Port({ port, row: { layers, needs, feeds }, snapshot, now, away, playerHref }: PortProps) {
  if (layers === null) return null;
  const fed = feeds.get(port.output_id);
  // A Node nobody hears from has nothing to say of now: what its Player reported before is no guide.
  const heard = !away && layers.node.reach === "online";
  return (
    <Boundary resetKey={now}>
      <PortLayer port={port} node={layers.node} feeds={fed ?? null} needs={needs} now={now} away={away} playerHref={playerHref}
        lost={fed === undefined ? null : interruptionFor(snapshot, fed.id)?.at ?? null}
        notReady={fed === undefined || !heard ? null : readinessFailure(snapshot, fed.id, port.output_id)} />
    </Boundary>
  );
}

/** The light Sensor wired to this Node, read and written through the house's lights. */
function LightSensor({ deviceId, read: { value: light, refresh } }: { deviceId: string; read: ReturnType<typeof useLightRead> }) {
  const { note, settle } = useSaveNote(refresh);
  return (
    <Section title="Light Sensor" frame="plain">
      <NodeLight sensor={light.rooms === null ? undefined : sensorOfPi(light.rooms.sensors, deviceId)}
        refused={light.refused === null ? [] : refusedOfPi(light.refused.refused, deviceId)}
        since={(at) => sinceTime(at)} unread={light.failed} note={note}
        onSaveSensor={async (name) => {
          const sensors = light.rooms?.sensors ?? [];
          const known = sensorOfPi(sensors, deviceId);
          const target = known !== undefined ? { id: known.id } : newId(name, sensors.map((each) => each.id));
          if ("problem" in target) return target.problem;
          return settle(saveSensor(target.id, piSensor(name, deviceId)), `Saved ${name}.`,
            (answer) => refusalWords("Not saved", answer.error));
        }}
        onRemoveSensor={(sensor: SensorView) => settle(removeSensor(sensor.id), `Removed ${sensor.sensor.name}.`,
          (answer) => refusalWords("Not removed", answer.error))} />
    </Section>
  );
}

/** Disconnect every Frame while it feeds one, else Retire: also for a Node no Player enrolled on. Its
 * dialogs outlive the zone, which goes as soon as the Node reads retired. */
function DangerZone({ row, snapshot, writes, refresh, onDone, finalFocus }: {
  row: NodeRow; snapshot: object | null; writes: PiWrites; refresh: () => Promise<unknown>; onDone: (words: string) => void;
  /** After a taken Retire, when its button is gone. */
  finalFocus: () => HTMLElement | null;
}) {
  const { deviceId, name } = row;
  const retireRef = useRef<HTMLButtonElement | null>(null);
  const disconnectRef = useRef<HTMLButtonElement | null>(null);
  const [retiring, setRetiring] = useState(false);
  const [disconnecting, setDisconnecting] = useState<DisconnectAllRequest | null>(null);
  return (
    <>
      {!row.retired && (
        <Section title="Danger zone" frame="plain">
          {row.feeds.size > 0 ? (
            <Stack>
              <Buttons>
                <Button ref={disconnectRef} onClick={() => setDisconnecting(disconnectAllRequest(snapshot, name, deviceId))}>
                  {DISCONNECT_ALL}
                </Button>
              </Buttons>
              <Note>{RETIRE_LATER}</Note>
            </Stack>
          ) : (
            <Buttons><Button ref={retireRef} onClick={() => setRetiring(true)}>{RETIRE}</Button></Buttons>
          )}
        </Section>
      )}
      {retiring && (
        <RetireDialog node={name} deviceId={deviceId}
          ports={(row.layers?.ports ?? []).map((port) => portName(port.output_id))} writes={writes} refresh={refresh}
          finalFocus={finalFocus}
          onClose={(taken) => {
            setRetiring(false);
            if (taken) onDone(`${name} is retired.`);
          }} />
      )}
      {disconnecting !== null && (
        <DisconnectAllDialog request={disconnecting} writes={writes} refresh={refresh}
          finalFocus={() => retireRef.current ?? disconnectRef.current}
          onClose={() => setDisconnecting(null)} />
      )}
    </>
  );
}
