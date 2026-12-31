import { callApi } from "../../apiWrite.js";
import type { NodeLogView } from "../../generated/contract";
import type { Answer } from "../answer";

/* What a Node logged, as Central holds it (central/fleet/node_log.py). */

export interface LogFilter {
  /** Only warnings and errors. */
  problems: boolean;
  /** Only lines that hold this, in any case; "" for every line. */
  find: string;
}

const logPath = (deviceId: string) => `/v1/operator/node/devices/${encodeURIComponent(deviceId)}/log`;

/** Everything held, as a text file the browser saves. */
export const logFile = (deviceId: string) => `${logPath(deviceId)}.txt`;

/** One page, newest first: from the newest line, or older than `before`. */
export function readNodeLog(deviceId: string, { problems, find }: LogFilter, before: number | null): Promise<Answer<"log", NodeLogView>> {
  const query = new URLSearchParams({ problems: String(problems) });
  if (find !== "") query.set("find", find);
  if (before !== null) query.set("before", String(before));
  return callApi("log", `${logPath(deviceId)}?${query}`, { method: "GET" }) as Promise<Answer<"log", NodeLogView>>;
}
