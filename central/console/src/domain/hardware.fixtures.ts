/**
 * Story data for Hardware and a Node's page: layers, what a person is needed for, Central's state and a
 * fleet host read, in Central's served shapes (central/fleet/node_layers.py, needs_you.py,
 * central_layer.py). Fixtures only; no live read.
 */
import type {
  CentralLayerView, DisplayLayerView, NeedsYou, NeedsYouCount, NodeLayersView, NodeLayerView, PlayerLayerView, PortLayerView,
} from "../generated/contract";
import { fedFrame } from "./fed-frame";
import type { HostsDocument, HostsNow, ServedNode } from "./hosts-read";

/** 2026-10-13 14:40 UTC: Central's time of every read here. */
export const AT = 1_791_902_400;
const HOUR = 3600;
const DAY = 24 * HOUR;
const BOOT = "11111111-2222-3333-4444-555555555555";
const VERSION = "v0.52.0";

/** What is left of a Node's own statement when it is not heard, or has none to make. */
export const SILENT_NODE = { version: null, boot: null, kind: null, start: null, wrong: "cant_tell", since: null } as const;
export const SILENT_PLAYER: PlayerLayerView = { state: "cant_tell", why_stopped: null, notes: [], version: null, since: null };

export const nodeLayer = (node: Partial<NodeLayerView> = {}): NodeLayerView => ({
  reach: "online", version: VERSION, boot: BOOT, kind: "Raspberry Pi 5", start: { step: "done", failed: null }, wrong: [],
  since: AT - HOUR, last_heard: null, offered_release: null, ...node,
});

export const playerLayer = (player: Partial<PlayerLayerView> = {}): PlayerLayerView => ({
  state: "running", why_stopped: null, notes: [], version: "0.52.0", since: AT - HOUR, ...player,
});

/** The Node's clock, in the words its Display statements use. */
const ASKED = new Date((AT - 7 * HOUR) * 1000).toISOString();

export const displayLayer = (display: Partial<DisplayLayerView> = {}): DisplayLayerView => ({
  state: "on", since: AT - 7 * HOUR, last_answered: ASKED, last_power_change: "confirmed", drops_signal_when_off: false,
  identity: { maker: "MNN", name: "MNN", product: 4660, serial: "A1B2C3" }, ...display,
});
const NO_DISPLAY: DisplayLayerView = { state: "cant_tell", since: null, last_answered: null, last_power_change: null,
  drops_signal_when_off: false, identity: null };

export const portLayer = (port: Partial<PortLayerView> = {}): PortLayerView => ({
  output_id: "HDMI-A-1", state: "connected", since: AT - HOUR, picture_size: [2560, 1440], meant_off: false, no_picture: null,
  display: displayLayer(), ...port,
});

/** The second port with nothing in it. */
export const emptyPort = (port: Partial<PortLayerView> = {}): PortLayerView =>
  portLayer({ output_id: "HDMI-A-2", state: "disconnected", picture_size: null, display: NO_DISPLAY, ...port });

export const layers = ({ node = {}, player = {}, ports = [portLayer(), emptyPort()] }: {
  node?: Partial<NodeLayerView>; player?: Partial<PlayerLayerView>; ports?: PortLayerView[];
} = {}): NodeLayersView => ({ node: nodeLayer(node), player: playerLayer(player), ports });

/** Every layer of a Node Central does not reach. */
const unheard = (node: Partial<NodeLayerView>): NodeLayersView => ({
  node: nodeLayer({ ...SILENT_NODE, ...node }), player: SILENT_PLAYER,
  ports: [portLayer({ state: "cant_tell", since: null, picture_size: null, display: NO_DISPLAY })],
});

export const KITCHEN = fedFrame("kitchen", "Kitchen");

export const WORKING: CentralLayerView = {
  state: "working", faults: [],
  jobs: (["runtime", "planning", "settle", "status", "measurement"] as const).map((name) =>
    ({ name, state: "ok" as const, reason: null, since: null, last_success: AT - 2 })),
};

/** What Central calls each Node of this house: by the Frames it feeds, else by its serial, but for one a person named. */
const NAMES: Readonly<Record<string, string>> = {
  "device-a": "Kitchen and Hall Node", "device-b": "Stairs Node", "device-c": "Mantel Pi", "device-d": "Node a04f2d",
  "device-e": "Node b2270e", "device-r": "Node 77e1c4",
};
const called = (device: string): string => NAMES[device] ?? device;

const node = (serial: string, stated: NodeLayersView, needs: readonly NeedsYou[] = []): ServedNode & { serial: string } => ({
  device_id: `device-${serial.slice(-1)}`, serial, name: called(`device-${serial.slice(-1)}`), given_name: null, layers: stated, needs_you: needs, host: null, facts: null,
});

const NOT_RESPONDING: NeedsYou = { layer: "player", word: "not_responding", severity: "alarm" };
const GONE: NeedsYou = { layer: "node", word: "offline", severity: "alarm" };

const A = node("100000003f2a9a", layers({ player: { state: "not_responding" } }), [NOT_RESPONDING]);
const B = node("1000000091c07b", unheard({ reach: "offline", last_heard: AT - 5 * HOUR }), [GONE]);
const C = { ...node("100000005b11dc", layers()), given_name: "Mantel Pi" };
const D = node("10000000a04f2d", unheard({ reach: "offline", last_heard: AT - 2 * DAY }));
const E = node("10000000b2270e", layers({ player: { state: "starting_up" }, ports: [emptyPort()] }));

export const hostsDocument = (devices: readonly ServedNode[], central: CentralLayerView = WORKING): HostsDocument => {
  const rows = [...devices.map((each) => each.needs_you), central.faults.filter((fault) => fault.severity !== null)]
    .filter((row) => row.length > 0);
  const count: NeedsYouCount = { count: rows.length, severity: rows.length === 0 ? null : "alarm" };
  return { read_at: AT, central, needs_you: count, devices };
};
export const readNow = (devices: readonly ServedNode[], central?: CentralLayerView): HostsNow =>
  ({ state: "read", last: hostsDocument(devices, central) });

export const MIXED = readNow([A, B, C, D, E]);
export const ALL_WELL = readNow([{ ...A, layers: layers(), needs_you: [] }, { ...B, layers: layers(), needs_you: [] }, C]);
export const STALE: HostsNow = { state: "away", last: MIXED.last! };
export const OLDER = readNow([{ ...A, layers: { ...unheard({}), node: nodeLayer(SILENT_NODE) }, needs_you: [] }]);
export const SPARE_OFFLINE = readNow([D]);
/** Central up, its side to the Nodes down: every Node reads Can't tell, and one row needs a person. */
export const CENTRAL_AT_FAULT = readNow([A, C].map((each) => ({ ...each, needs_you: [], layers: unheard({ reach: "cant_tell" }) })),
  { ...WORKING, state: "at_fault", faults: [{ code: "nodes_unreachable", severity: "alarm" }] });

const player = (device: string, registered: number, retired: number | null = null) => ({
  id: `player-${device}`, device_id: device, node_name: called(device), node_given_name: device === "device-c" ? "Mantel Pi" : null, registered_at: registered, last_seen: AT - DAY, last_report_at: AT - 4, retired_at: retired,
  authority_epoch: 3,
});
const FRAMES = [["kitchen", "Kitchen", "device-a", "HDMI-A-1"], ["hall", "Hall", "device-a", "HDMI-A-2"],
  ["stairs", "Stairs", "device-b", "HDMI-A-1"], ["living", "Living room", "device-c", "HDMI-A-1"]] as const;

/** The snapshot of the Nodes in `of` (by device id), with the Frames placed on them. */
export const snapshotOf = (...of: readonly string[]) => ({
  readAt: AT,
  inventory: {
    read_at: AT,
    frames: FRAMES.filter(([, , device]) => of.includes(device))
      .map(([id, name, device, output]) => ({ id, name, device_id: device, output_id: output, generation: 1 })),
    players: of.map((device, index) => player(device, index, device === "device-r" ? AT - 3 * DAY : null)),
    outputs: of.flatMap((device) => ["HDMI-A-1", "HDMI-A-2"].map((output) => ({ device_id: device, output_id: output, reported_at: AT,
      observation: { connected: output === "HDMI-A-1", width_px: 2560, height_px: 1440 } }))),
  },
});
export const SNAPSHOT = snapshotOf("device-a", "device-b", "device-c", "device-d", "device-e", "device-r");

/** Each box's serial, as the shell's boot facts hold it. */
export const BOOT_FACTS = { loaded: true, unavailable: false,
  devices: new Map([A, B, C, D, E].map(({ device_id, serial }) => [device_id, { device_id, serial, name: called(device_id) }])) };
