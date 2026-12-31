import { useEffect, useRef, useState } from "react";

import { Note } from "../patterns/fact-row";
import { POWER, power as powerWords } from "../powerWords.js";
import { formatRoute } from "../routes.js";
import { Link } from "../ui/link";
import { Section } from "../ui/section";
import { Stack } from "../ui/stack";

/** A Node that does not hold the Night off, house time and holds stored now (central/power/views.py
 * `UnreachedNode`): each Node works its own on and off times out from what it holds. */
export interface UnreachedNode {
  device_id: string;
  frame_ids: readonly string[];
  why: "offline" | "waiting" | "cant-tell";
}

const WORDS = { offline: "nodeOffline", waiting: "nodeWaiting", "cant-tell": "nodeCantTell" } as const;

/**
 * What to say of `now`'s Nodes, given the read before: a Node takes a change within a moment, so one that
 * was sent it is named only when the read before named it too.
 */
export function stillUnreached(before: readonly UnreachedNode[], now: readonly UnreachedNode[]): UnreachedNode[] {
  return now.filter((node) => node.why !== "waiting" || before.some((seen) => seen.device_id === node.device_id));
}

export type UnreachedRead = { ok: true; nodes: UnreachedNode[] } | { ok: false; error: string };

/**
 * The Nodes a press did not reach, read again at every snapshot (`at`) while `asking`; none before, nor
 * once it stops. A read that fails keeps the last one.
 */
export function useUnreached(read: () => Promise<UnreachedRead>, asking: boolean, at: number | null): readonly UnreachedNode[] {
  const [said, setSaid] = useState<readonly UnreachedNode[]>([]);
  const before = useRef<readonly UnreachedNode[]>([]);
  useEffect(() => {
    if (!asking) {
      before.current = [];
      return undefined;
    }
    let current = true;
    void read().then((answer) => {
      if (!current || !answer.ok) return;
      const last = before.current;
      before.current = answer.nodes;
      setSaid(stillUnreached(last, answer.nodes));
    });
    return () => { current = false; };
  }, [read, asking, at]);
  return asking ? said : [];
}

export interface UnreachedNodesProps {
  nodes: readonly UnreachedNode[];
  /** Every current Frame's name, by id. */
  names: Readonly<Record<string, string>>;
}

/** The Nodes a change of Night off, All off or All on did not reach, by their Frames; nothing when every
 * Node has it. */
export function UnreachedNodes({ nodes, names }: UnreachedNodesProps) {
  if (nodes.length === 0) return null;
  return (
    <Section title={POWER.notEverywhere} frame="plain">
      <Stack>
        {nodes.map((node) => (
          <Note key={node.device_id}>
            {powerWords(WORDS[node.why], { frames: node.frame_ids.map((frameId) => names[frameId] ?? frameId).join(", ") })}
            {" "}
            <Link href={formatRoute({ section: "hardware", id: node.device_id })}>{POWER.openNode}</Link>
          </Note>
        ))}
      </Stack>
    </Section>
  );
}
