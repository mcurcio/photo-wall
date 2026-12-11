/**
 * What a Node last stated of its numbers, unjudged: no band, no limit, no verdict (how the Node is, it
 * says itself, domain/node-words.ts). Its page lists them under its Node section's Details. Pure.
 */
import { words } from "../facts.js";
import { gigabytes } from "../health.js";
import type { ServedNode, StatedMetrics } from "./hosts-read.ts";

export interface NodeReadings {
  /** When Central recorded the numbers; null: none stated. */
  statedAt: number | null;
  values: { label: string; text: string }[];
  /** Each number the newest sample carries, known or not, as "name: value unit". */
  every: string[];
}

/** The numbers with a label of their own, as they read. */
const NUMBERS = {
  soc_temperature: { label: "Temperature", text: (value: number) => `${value} °C` },
  cpu_busy: { label: "CPU", text: (value: number) => `${value} % busy` },
  runtime_available: { label: "Storage", text: (value: number) => `${gigabytes(value)} GB free in /run` },
  link_speed: { label: "Link speed", text: (value: number) => `${value} Mb/s` },
};

/** A number stated exactly once; one stated twice is not shown, since nobody can tell which holds. */
function number(host: StatedMetrics | null, name: keyof typeof NUMBERS) {
  const [only, ...more] = (host?.metrics ?? []).filter((metric) => metric.name === name);
  if (only === undefined || more.length > 0 || !Number.isFinite(only.value)) return [];
  return [{ label: NUMBERS[name].label, text: NUMBERS[name].text(only.value) }];
}

const named = (label: string, value: string | null | undefined) => (value ? [{ label, text: value }] : []);

export function readings(node: ServedNode | null): NodeReadings {
  const host = node?.host ?? null;
  const facts = node?.facts ?? null;
  return {
    statedAt: host?.received_at ?? null,
    values: [
      ...number(host, "soc_temperature"), ...number(host, "cpu_busy"), ...number(host, "runtime_available"),
      ...named("Network address", facts?.address),
      ...named("Network", [facts?.interface, facts?.link_state].filter(Boolean).join(" ")), ...number(host, "link_speed"),
      ...named("Kernel", facts?.kernel_release), ...named("Base system", facts?.base_tag),
      ...named("Last start", facts?.reset_cause === "watchdog" ? "after a hardware watchdog reset" : null),
    ],
    every: (host?.metrics ?? []).map((stated) => `${words(stated.name)}: ${stated.value} ${stated.unit}`),
  };
}
