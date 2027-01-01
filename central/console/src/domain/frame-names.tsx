import { createContext, useContext, useMemo } from "react";
import type * as React from "react";

import { frameNames, UNKNOWN_FRAME } from "./fed-frame";

/** Every Frame's name by its id, as the snapshot on screen has it. */
const Names = createContext<ReadonlyMap<string, string>>(new Map());

/** The shell holds the one: what reads Frames by id (a Fit board, a copy's results) is never handed names,
 * so no page can forget to. */
export function FrameNames({ snapshot, children }: { snapshot: object | null; children: React.ReactNode }) {
  const names = useMemo(() => frameNames(snapshot), [snapshot]);
  return <Names.Provider value={names}>{children}</Names.Provider>;
}

/** What a Frame is called, by its id. */
export function useFrameName(): (frameId: string) => string {
  const names = useContext(Names);
  return useMemo(() => (frameId: string) => names.get(frameId) ?? UNKNOWN_FRAME, [names]);
}
