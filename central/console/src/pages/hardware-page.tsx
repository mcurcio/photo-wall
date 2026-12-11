import { CentralLayer } from "../domain/central-layer";
import { HardwareList } from "../domain/hardware-list";
import { type HostsRead, hostsNow } from "../domain/hosts-read";
import { HeadingLevel } from "../ui/section";
import { Stack } from "../ui/stack";
import type { CentralHealth } from "../domain/central-words";

export interface HardwarePageProps {
  snapshot: object | null;
  bootFacts: object | null;
  /** The shell's fleet host read; null while it is skipped (sign-in not confirmed). */
  hosts: HostsRead | null;
  /** The shell's /healthz poll. */
  health: CentralHealth;
}

/**
 * Hardware (`#/hardware`; design language T2): does every Node, and Central itself, work? Central
 * first (`id="central"`), because every Node reads Can't tell while it is away; then the Nodes.
 */
export function HardwarePage({ snapshot, bootFacts, hosts, health }: HardwarePageProps) {
  const now = hostsNow(hosts);
  const retry = hosts?.refresh === undefined ? undefined : () => void hosts.refresh?.();
  return (
    <HeadingLevel level={2}>
      <Stack>
        <div id="central">
          <CentralLayer central={now.state === "read" ? now.last.central : null} health={health}
            now={now.last?.read_at ?? null} loading={now.state === "loading"} onRetry={retry} />
        </div>
        <HardwareList snapshot={snapshot} bootFacts={bootFacts} hosts={now} onRetry={retry} />
      </Stack>
    </HeadingLevel>
  );
}
