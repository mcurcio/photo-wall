import { CONSTANTS } from "../generated/contract";

/** Central's answer to a new name. */
export type NameAnswer = { ok: true } | { ok: false; error: string };

const MAX = CONSTANTS.NAME_MAX;

/** Central's refusals of a Frame's, a Node's or a wall's name (central/registry.py `rename_frame`, `name_node`, `name_wall`), in words. */
const REFUSALS: Record<string, string> = {
  name_taken: "That name is taken",
  unknown_frame: "This Frame no longer exists",
  unknown_node: "This Node is no longer in use",
  unknown_wall: "This wall no longer exists",
  unreachable: "Central did not answer. Save again.",
};

/** What is wrong with a name before it is sent, or null: Central takes 1 to NAME_MAX characters. */
export const nameProblem = (name: string): string | null =>
  name.trim() === "" || name.trim().length > MAX ? `A name has 1 to ${MAX} characters` : null;

/** What is wrong with a room's label, which may be empty, or null. */
export const roomProblem = (room: string): string | null =>
  room.trim().length > MAX ? `A room's label has at most ${MAX} characters` : null;

/** Central's answer as a dialog says it: null once it is taken. */
export const nameRefusal = (answer: NameAnswer): string | null =>
  answer.ok ? null : REFUSALS[answer.error] ?? `Central refused it (${answer.error})`;
