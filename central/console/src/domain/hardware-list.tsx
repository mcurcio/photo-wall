import type { Severity } from "../design/tokens";
import { WORST_FIRST } from "../design/tokens";
import { type EntityColumn, type EntityGroup, EntityList, type EntityRowBase } from "../patterns/entity-list";
import { EmptyState } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import type { LayerChip } from "../patterns/layer-status";
import { ProblemCard } from "../patterns/problem-card";
import { formatRoute } from "../routes.js";
import { instantWords } from "../timeWords.js";
import { Link } from "../ui/link";
import { Inline, Stack } from "../ui/stack";
import { StatusChip } from "../ui/status-chip";
import type { HostsNow } from "./hosts-read";
import { CANT_TELL, CANT_TELL_CHIP } from "./layer-words";
import { needWords } from "./needs-you";
import { lastHeard, NODE_REACH_WORDS } from "./node-words";
import { type NodeRow, nodeRows } from "./nodes";
import { PLAYER_WORDS } from "./player-words";

const NONE = "—";
const NO_NODES = "Connect one to a display and to this network, then power it on. It appears here by itself.";

interface HardwareRow extends EntityRowBase {
  node: NodeRow;
  chips: readonly LayerChip[];
  receipt?: string;
}

/** Central's last answer, worded for a line that says nothing is known since. */
export function cantTellSince({ last }: HostsNow): string | null {
  return last === null ? null : `${CANT_TELL} since ${instantWords(last.read_at, last.read_at)}: Central did not answer.`;
}

const worst = (severities: readonly Severity[]): Severity =>
  WORST_FIRST.find((severity) => severities.includes(severity)) ?? "ok";

/**
 * One Node's state in chips: whether it is reached, then each thing Central lists a person is needed
 * for, then a Player that is starting. What is well, and what nobody is needed for, is on its own page.
 */
function stateOf(node: NodeRow, now: number | null): Pick<HardwareRow, "chips" | "receipt" | "severity"> {
  if (node.layers === null || node.layers.node.reach === "cant_tell") return { chips: [CANT_TELL_CHIP], severity: "unknown" };
  const { node: own, player } = node.layers;
  const offline = node.needs.find((need) => need.layer === "node" && need.word === "offline");
  const reach: LayerChip = { label: NODE_REACH_WORDS[own.reach],
    severity: own.reach === "online" ? "ok" : offline?.severity ?? "unknown" };
  const chips = [reach, ...node.needs.filter((need) => need !== offline)
    .map((need) => ({ severity: need.severity, label: needWords(need) })),
  ...(player.state === "starting_up" ? [{ severity: "notice" as const, label: `Player: ${PLAYER_WORDS.starting_up}` }] : [])];
  return { chips, receipt: lastHeard(own, now),
    severity: node.needs.length > 0 ? worst(node.needs.map((need) => need.severity)) : reach.severity };
}

const COLUMNS: readonly EntityColumn<HardwareRow>[] = [
  { id: "node", header: "Node", rowHeader: true, cell: ({ node }) => (
    <>
      <Link href={formatRoute({ section: "hardware", id: node.deviceId })}>{node.name}</Link>
      {node.layers?.node.kind != null && <Note>{node.layers.node.kind}</Note>}
    </>
  ) },
  { id: "state", header: "State", card: "bare", cell: ({ chips, receipt }) => (
    <Inline>
      {chips.map((chip) => <StatusChip key={chip.label} severity={chip.severity}>{chip.label}</StatusChip>)}
      {receipt !== undefined && <Note>{receipt}</Note>}
    </Inline>
  ) },
  { id: "frames", header: "Frames", cell: ({ node }) => (node.feeds.size === 0 ? NONE
    : [...node.feeds.values()].map((frame, index) => (
      <span key={frame.id}>{index > 0 && ", "}<Link href={frame.href}>{frame.name}</Link></span>
    ))) },
  { id: "version", header: "Version", card: "left-out", cell: ({ node }) => node.layers?.node.version ?? NONE },
];

const RETIRED: readonly EntityColumn<HardwareRow>[] = [
  COLUMNS[0] as EntityColumn<HardwareRow>,
  { id: "state", header: "State", card: "bare", cell: ({ node }) => node.record.standingLabel },
];

export interface HardwareListProps {
  snapshot: object | null;
  bootFacts: object | null;
  hosts: HostsNow;
  onRetry?: () => void;
}

/**
 * The Nodes (design language T2), one row each, in three groups: Feeds a Frame and Feeds no Frame,
 * each worst first by what Central says a person is needed for, then Retired. A row says each layer's
 * word as its layer stated it; with Central away every chip is one Can't tell, and the rows stay.
 */
export function HardwareList({ snapshot, bootFacts, hosts, onRetry }: HardwareListProps) {
  const away = hosts.state === "away";
  const now = hosts.last?.read_at ?? null;
  const rows = nodeRows(snapshot, bootFacts, hosts).map((node): HardwareRow => ({
    key: node.deviceId, node,
    ...(node.retired ? { chips: [], severity: null }
      : away ? { chips: [CANT_TELL_CHIP], severity: "unknown" as const } : stateOf(node, now)),
  }));
  const groups: EntityGroup<HardwareRow>[] = [
    { title: "Feeds a Frame", worstFirst: true, rows: rows.filter(({ node }) => !node.retired && node.feeds.size > 0) },
    { title: "Feeds no Frame", worstFirst: true, rows: rows.filter(({ node }) => !node.retired && node.feeds.size === 0) },
    { title: "Retired", columns: RETIRED, rows: rows.filter(({ node }) => node.retired) },
  ];
  if (away && hosts.last === null) {
    return (
      <EntityList label="Nodes" columns={COLUMNS} groups={[]} empty={
        <ProblemCard scope="central" verdict={{ ...CANT_TELL_CHIP, receipt: null }}
          what="Central did not answer, so its Nodes cannot be listed." doing="The page tries again by itself."
          action={onRetry === undefined ? undefined : { label: "Try again", onAction: onRetry }} />
      } />
    );
  }
  return (
    <EntityList label="Nodes" columns={COLUMNS} groups={groups} loading={hosts.state === "loading"}
      notes={away && <Note live>{cantTellSince(hosts)}</Note>}
      empty={<Stack><strong>No Nodes yet</strong><EmptyState>{NO_NODES}</EmptyState></Stack>} />
  );
}
