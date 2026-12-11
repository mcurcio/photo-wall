import type * as React from "react";

import type { NodeFault, NodeLayersView, NodeLayerView, NodeRebootView } from "../generated/contract";
import { FactRow, Note } from "../patterns/fact-row";
import { StepProgress } from "../patterns/step-progress";
import { dateTime } from "../timeWords.js";
import { Disclosure } from "../ui/disclosure";
import { Inline, Stack } from "../ui/stack";
import { StatusChip } from "../ui/status-chip";
import { ASK_LATE } from "./ask-steps";
import {
  NODE_FAULT_SEVERITY, NODE_FAULTS, NODE_HEALTHY, NODE_REACH_SEVERITY, NODE_REACH_WORDS, nodeUnknownWhy, rebootNotOffered,
  startLine,
} from "./node-words";
import { rebootAskedAt, rebootSteps, rebootWords } from "./reboot";

/**
 * The Node itself on the Pi page (decision 0038): whether Central reaches it, what kind it is, which
 * release it runs, what it says is wrong with it and how far its start got, in the words its own layer
 * states; and its newest reboot, a person's or an Install's, from Central's one judgement of it. The
 * layers come on the fleet host read, the reboot on the device read; nothing is worked out here.
 */

const CANT_TELL = NODE_REACH_WORDS.cant_tell;

export interface PiNodeProps {
  /** `layersOf`; null: not read. */
  layers: NodeLayersView | null;
  /** The Node's newest reboot (`newestReboot`); null: none kept, or not read. */
  reboot: NodeRebootView | null;
  /** The page shows this reboot's steps already (it was asked here): they are not drawn twice. */
  rebootShown?: boolean;
}

/** The Node section's body. Nothing but its reach is shown of a Node Central does not reach. */
export function PiNode({ layers, reboot, rebootShown = false }: PiNodeProps): React.JSX.Element {
  if (layers === null) return <Note>The Node&apos;s state is not read yet.</Note>;
  const { node } = layers;
  const unknown = nodeUnknownWhy(layers);
  const notOffered = rebootNotOffered(layers);
  return (
    <Stack>
      <Inline>
        <StatusChip severity={NODE_REACH_SEVERITY[node.reach]}>{NODE_REACH_WORDS[node.reach]}</StatusChip>
        <Health node={node} />
      </Inline>
      {node.reach === "online" && (
        <>
          <StartNote node={node} />
          <FactRow label="Kind" tone={node.kind === null ? "unknown" : "reported"}>{node.kind ?? CANT_TELL}</FactRow>
          <FactRow label="Version" tone={node.version === null ? "unknown" : "reported"}>{node.version ?? CANT_TELL}</FactRow>
          {node.wrong === "cant_tell" && <FactRow label="Health" tone="unknown">{CANT_TELL}</FactRow>}
        </>
      )}
      {unknown !== null && <Note>{unknown}</Note>}
      {notOffered !== null && <Note>{notOffered}</Note>}
      {reboot !== null && !rebootShown && rebootOpen(reboot, node) && <NodeReboot reboot={reboot} />}
      {(node.boot !== null || reboot !== null) && (
        <Disclosure summary="Details">
          {node.boot !== null && <FactRow label="This start" tone="reported">{node.boot}</FactRow>}
          {reboot !== null && <RebootFacts reboot={reboot} />}
        </Disclosure>
      )}
    </Stack>
  );
}

/** What the Node says is wrong with it, a chip each, or Healthy. Can't tell is said below, with why. */
function Health({ node }: { node: NodeLayerView }) {
  if (node.wrong === "cant_tell") return null;
  if (node.wrong.length === 0) return <StatusChip severity="ok">{NODE_HEALTHY}</StatusChip>;
  const words = (fault: NodeFault) => (fault === "start_failed" ? startLine(node.start) : null) ?? NODE_FAULTS[fault];
  return <>{node.wrong.map((fault) => <StatusChip key={fault} severity={NODE_FAULT_SEVERITY[fault]}>{words(fault)}</StatusChip>)}</>;
}

/** How far its start got, while it is not done; one that failed is said once, as its fault. */
function StartNote({ node }: { node: NodeLayerView }) {
  const line = startLine(node.start);
  const said = node.wrong !== "cant_tell" && node.wrong.includes("start_failed");
  return line === null || said ? null : <Note>{line}</Note>;
}

/** Whether a reboot still has something to say: it has not ended well, and an Install's version has
 * not arrived by another start meanwhile. */
function rebootOpen(reboot: NodeRebootView, node: NodeLayerView): boolean {
  return reboot.state !== "done" && (reboot.version === null || reboot.version !== node.version);
}

const asked = (reboot: NodeRebootView): string => {
  const at = rebootAskedAt(reboot);
  return at === null ? "" : ` ${dateTime(at)}`;
};

/** The newest reboot's steps, whoever asked it: another page, another person or an Install. */
function NodeReboot({ reboot }: { reboot: NodeRebootView }) {
  const title = reboot.version === null ? `Reboot asked${asked(reboot)}` : `Reboot for ${reboot.version}, asked${asked(reboot)}`;
  return (
    <Stack label={title}>
      <Note>{title}</Note>
      <StepProgress label={title} steps={rebootSteps(reboot)} />
      {reboot.state === "late" && <Note>{`${ASK_LATE}.`}</Note>}
    </Stack>
  );
}

/** The newest reboot as Central recorded it. */
function RebootFacts({ reboot }: { reboot: NodeRebootView }) {
  return (
    <>
      <FactRow label="Newest reboot" tone="set">{`${rebootWords(reboot)}, asked${asked(reboot)} by ${reboot.by}`}</FactRow>
      <FactRow label="Reason" tone="set">{reboot.reason}</FactRow>
      <FactRow label="Request" tone="set">{reboot.request_id}</FactRow>
    </>
  );
}
