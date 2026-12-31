import { useEffect, useRef, useState } from "react";

import { Note } from "../patterns/fact-row";
import { POWER, power as powerWords } from "../powerWords.js";
import { formatRoute } from "../routes.js";
import { Link } from "../ui/link";
import { Section } from "../ui/section";
import { Stack } from "../ui/stack";

/** A Node that does not hold what is stored for it now (central/node_reach.py `UnreachedNode`): each Node
 * works its own on and off times, and keeps its displays' pictures, from what it holds. */
export interface UnreachedNode {
  device_id: string;
  frame_ids: readonly string[];
  why: "offline" | "waiting" | "cant-tell";
}

const POWER_KEYS = { offline: "nodeOffline", waiting: "nodeWaiting", "cant-tell": "nodeCantTell" } as const;

/** What each kind of setting says of a Node without it, by why. */
const WORDS: Record<"power" | "picture", (why: UnreachedNode["why"], frames: string) => string> = {
  power: (why, frames) => powerWords(POWER_KEYS[why], { frames }),
  picture: (why, frames) => ({
    offline: `Central can't reach the Node of ${frames}. It goes on with the picture settings it has, and takes these when it is back.`,
    waiting: `The Node of ${frames} was sent these picture settings and has not taken them.`,
    "cant-tell": `Central can't tell whether the Node of ${frames} has these picture settings.`,
  })[why],
};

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
  /** What was changed: Night off and the holds, or picture settings. */
  about?: "power" | "picture";
}

/** The Nodes a change (Night off, All off or All on, or a copy of picture settings) did not reach, by their Frames; nothing when every
 * Node has it. */
export function UnreachedNodes({ nodes, names, about = "power" }: UnreachedNodesProps) {
  if (nodes.length === 0) return null;
  return (
    <Section title={POWER.notEverywhere} frame="plain">
      <Stack>
        {nodes.map((node) => (
          <Note key={node.device_id}>
            {WORDS[about](node.why, node.frame_ids.map((frameId) => names[frameId] ?? frameId).join(", "))}
            {" "}
            <Link href={formatRoute({ section: "hardware", id: node.device_id })}>{POWER.openNode}</Link>
          </Note>
        ))}
      </Stack>
    </Section>
  );
}
