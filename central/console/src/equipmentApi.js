import { apiWrite, callApi } from "./apiWrite.js";
import { answerUnknown, CHANGED_MESSAGE, UNKNOWN_MESSAGE } from "./sendOutcome.js";

/**
 * The one equipment write module (slice 2 §6): bind, unbind and retire,
 * each with its words. Every write goes through {@link apiWrite} (the write fence) and
 * answers ONE shape, domain/equipment.ts `EquipmentAnswer`, so the Frame page's Hardware, the Node
 * pages and the confirmation dialogs read the same outcomes:
 *
 *  - "done":    2xx. It carries no words: the success sentence is the caller's.
 *  - "already": the effect is already in place (unbind: 404 not_bound or
 *               unknown_frame).
 *  - "changed": 409 binding_generation_conflict — the Frame moved since the
 *               operator captured its generation. Never resent.
 *  - "refused": any other 4xx, with the reason in plain words.
 *  - "unknown": the request threw (timeout or network error) or answered 5xx
 *               (a gateway or server failure): Central may or may not have
 *               applied it.
 *
 * Every answer but done carries its verb's words, never empty: a verb's own table for its codes,
 * else ALREADY_MESSAGE, CHANGED_MESSAGE (bind words its own conflict) and UNKNOWN_MESSAGE.
 * The caller refreshes the page after a write (the domain's `refresh`).
 *
 * @typedef {import("./domain/equipment.ts").EquipmentAnswer} EquipmentAnswer
 */

// UNKNOWN_MESSAGE and CHANGED_MESSAGE live with the outcome pattern (sendOutcome.js); "already" is
// the equipment writes' own.
export const ALREADY_MESSAGE = "Already done.";

const GONE_NODE = "That Player is no longer available. Choose another.";

const BIND_MESSAGES = {
  binding_generation_conflict: "This Frame changed — reload and review its binding.",
  output_already_bound: "That output was just bound elsewhere. Choose another.",
  unknown_or_retired_node: GONE_NODE,
  unknown_output: GONE_NODE,
  unknown_frame: "This frame no longer exists.",
};

const RETIRE_MESSAGES = {
  node_bound: "This Node still feeds a Frame. Disconnect every Frame first.",
  unknown_node: "This Node is no longer known to Central.",
};

/**
 * Send one write and classify its answer, worded by its verb.
 *
 * @param {string} path
 * @param {{method: string, body?: any}} init
 * @param {{codes: Record<string, string>, already: Set<string>, refused: string}} words the verb's
 *   words: code -> sentence, the codes meaning the effect is already in place, and the sentence
 *   for an unmapped refusal
 * @returns {Promise<EquipmentAnswer>}
 */
async function send(path, init, { codes, already, refused }) {
  let result;
  try {
    result = await apiWrite(path, init);
  } catch {
    return { outcome: "unknown", code: null, message: UNKNOWN_MESSAGE };
  }
  if (result.ok) {
    return { outcome: "done" };
  }
  if (answerUnknown(result)) { // any 5xx: no equipment refusal is served as one
    return { outcome: "unknown", code: null, message: UNKNOWN_MESSAGE };
  }
  const code = result.error ?? String(result.status);
  if (code === "binding_generation_conflict") {
    return { outcome: "changed", code, message: codes[code] ?? CHANGED_MESSAGE };
  }
  if (already.has(code)) {
    return { outcome: "already", code, message: ALREADY_MESSAGE };
  }
  return { outcome: "refused", code, message: codes[code] ?? refused };
}

/**
 * Bind an Output to a Frame: PUT /v1/operator/frames/{id}/binding with the
 * explicit Node and port the operator chose and the Frame generation they
 * saw when they chose it (the server's optimistic fence, central/registry.py).
 *
 * @param {string} frameId
 * @param {string} deviceId
 * @param {string} outputId
 * @param {number} expectedGeneration captured when the operator chose
 * @returns {Promise<EquipmentAnswer>}
 */
export function bind(frameId, deviceId, outputId, expectedGeneration) {
  return send(
    `/v1/operator/frames/${frameId}/binding`,
    {
      method: "PUT",
      body: { device_id: deviceId, output_id: outputId, expected_generation: expectedGeneration },
    },
    { codes: BIND_MESSAGES, already: new Set(), refused: "Bind failed — please retry." },
  );
}

/**
 * Unbind a Frame: DELETE /v1/operator/frames/{id}/binding under the same fence.
 *
 * @param {string} frameId
 * @param {number} expectedGeneration captured when the operator opened the dialog
 * @returns {Promise<EquipmentAnswer>}
 */
export function unbind(frameId, expectedGeneration) {
  return send(
    `/v1/operator/frames/${frameId}/binding`,
    { method: "DELETE", body: { expected_generation: expectedGeneration } },
    // Its conflict is CHANGED_MESSAGE, its 404s ALREADY_MESSAGE.
    { codes: {}, already: new Set(["not_bound", "unknown_frame"]), refused: "Unbind failed — please retry." },
  );
}

/**
 * Retire a Node: POST /v1/operator/node/devices/{id}/retire (no body). Permanent:
 * a retired serial is refused at enrollment. Central refuses (409
 * node_bound) while any of its Outputs is bound; retiring twice is a no-op.
 *
 * @param {string} deviceId
 * @returns {Promise<EquipmentAnswer>}
 */
export function retireNode(deviceId) {
  return send(
    `/v1/operator/node/devices/${encodeURIComponent(deviceId)}/retire`,
    { method: "POST" },
    { codes: RETIRE_MESSAGES, already: new Set(), refused: "Retire failed — please retry." },
  );
}

/**
 * Name a Node, or take its name back (null): PUT /v1/operator/node/devices/{id}/name. Names are unique
 * among the Nodes in use, ignoring case: a taken one answers 409 `name_taken`.
 *
 * @param {string} deviceId
 * @param {string|null} name
 * @returns {Promise<import("./domain/given-name.ts").NameAnswer>}
 */
export function nameNode(deviceId, name) {
  return callApi("named", `/v1/operator/node/devices/${encodeURIComponent(deviceId)}/name`, { method: "PUT", body: { name } });
}

// Each Frame's result in a "Disconnect every Frame" sequence, in plain words.
const SEQUENCE_LABELS = {
  done: "disconnected",
  changed: "changed since you opened this",
  already: "already done",
  unknown: "outcome unknown",
  "not-attempted": "not attempted",
};

/**
 * "Disconnect every Frame" (slice 2 §7; a Node's page's danger zone) is a SEQUENCE, not a batch: one fenced unbind per
 * Frame, in order, each carrying the generation captured when the dialog
 * opened. A stale generation is never resent. A conflict or "already done"
 * continues to the next Frame; an unknown outcome stops, and the rest are not
 * attempted.
 *
 * @param {ReadonlyArray<{frameId: string, generation: number}>} targets
 * @returns {Promise<Array<import("./domain/equipment.ts").SequenceResult>>}
 */
export async function unbindSequence(targets) {
  const results = [];
  let stopped = false;
  for (const { frameId, generation } of targets) {
    if (stopped) {
      results.push({ frameId, outcome: "not-attempted", label: SEQUENCE_LABELS["not-attempted"] });
      continue;
    }
    const result = await unbind(frameId, generation);
    results.push({
      frameId,
      outcome: result.outcome,
      label: SEQUENCE_LABELS[result.outcome] ?? result.message,
    });
    stopped = result.outcome === "unknown";
  }
  return results;
}

/**
 * The port domain modules write through (domain/equipment.ts `PortWrites`, `PiWrites`): its one
 * implementation, handed in by the route or legacy host that renders them.
 *
 * @type {Readonly<import("./domain/equipment.ts").PortWrites & import("./domain/equipment.ts").PiWrites>}
 */
export const equipmentWrites = Object.freeze({
  bind, unbind, unbindAll: unbindSequence, retire: retireNode, name: nameNode,
});
