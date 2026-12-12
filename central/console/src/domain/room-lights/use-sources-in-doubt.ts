import { useCallback } from "react";

import { usePolledRead } from "../../polledRead.js";
import { readCentralErrors, readRoomLights } from "./api";
import { lightNames } from "./model";
import type { SourcesRead } from "./sources-in-doubt";

/** How often the room lights Central is in doubt of are read again: as often as the Frames read the
 * house's lights, so a doubt cleared leaves the page within it. */
const CADENCE_MS = 5000;

/** The room lights Central is in doubt of, and each light's name by its id. */
export interface NamedSourcesRead extends SourcesRead {
  names: Readonly<Record<string, string>>;
}

const NOT_READ: NamedSourcesRead = Object.freeze({ view: null, failed: false, names: Object.freeze({}) });

/** Central's errors and the lights' names, read together while the page is shown (Home, House › Lights);
 * a failed read keeps the last view and names and says it failed. */
export function useSourcesInDoubt(): NamedSourcesRead {
  const load = useCallback(async (previous: NamedSourcesRead): Promise<NamedSourcesRead> => {
    const [errors, rooms] = await Promise.all([readCentralErrors(), readRoomLights()]);
    return Object.freeze({
      view: errors.ok ? errors.view : previous.view,
      failed: !errors.ok,
      names: rooms.ok ? lightNames(rooms.view) : previous.names,
    });
  }, []);
  return usePolledRead(load, { cadenceMs: CADENCE_MS, initial: NOT_READ }).value;
}
