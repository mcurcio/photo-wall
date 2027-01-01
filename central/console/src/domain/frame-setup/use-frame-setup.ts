import { useCallback, useEffect, useRef, useState } from "react";

import type { Answer, HoldChange, SetupView, ToolId } from "../../generated/contract";
import {
  answerSetup, goBackSteps, holdPicture, openSetup, readSetup, type SetupRead, stayInSetup, stopSetup, takeNewSteps,
} from "../../frameSetupApi";
import { usePolledRead } from "../../polledRead.js";
import { CLOSED } from "./words";

const IDLE_MS = 10000;
const OPEN_MS = 1000;
const WAITING_MS = 300;             // an answer waits for the Frame: look again soon
const LEFT_MS = 500;                // a page gone this long has been left

/** A Frame's setup by eye as the page drives it. */
export interface FrameSetupState {
  view: SetupView | null;
  /** This page follows the tool in use. */
  following: boolean;
  busy: boolean;
  /** Why the last press was refused, a code (words.ts). */
  problem: string | null;
  /** How the last tool ended here, in Central's words, and the tool that leads to. */
  ended: { words: string; next: ToolId | null } | null;
  open: (tool: ToolId) => void;
  /** Follow a tool opened somewhere else, or before this page was loaded. */
  carryOn: () => void;
  answer: (answer: Answer) => void;
  stop: () => void;
  hold: (change: HoldChange) => void;
  /** Use the newer steps, or go back from the ones in use: at every Frame. */
  changeSteps: (to: "newer" | "back") => void;
}

/**
 * The Frame's setup (decisions 0048, 0066), read while `shown`: every 10 s, each second while this page follows a
 * tool (which keeps it open), and sooner while an answer waits for the Frame. Central holds the state: a
 * phone that locked, or another one, carries on where it stood. Leaving the page closes the tool, so the
 * photos and the lamps come back at once.
 */
export function useFrameSetup(frameId: string, shown: boolean): FrameSetupState {
  const [view, setView] = useState<SetupView | null>(null);
  const [followed, setFollowed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [ended, setEnded] = useState<FrameSetupState["ended"]>(null);
  const newest = useRef<{ view: SetupView | null; followed: string | null }>({ view: null, followed: null });
  const pressing = useRef(false);
  const presses = useRef(0);          // a read that set off before the last press says what was before it
  const stopping = useRef(false);     // Stop was pressed while an answer was on its way
  const left = useRef(false);

  const take = useCallback((next: SetupView) => {
    const held = newest.current;
    if (held.followed !== null && next.sitting?.sitting_id !== held.followed) {
      setEnded(next.ended ?? { words: CLOSED, next: null });
      setFollowed(null);
      held.followed = null;
    }
    held.view = next;
    setView(next);
  }, []);

  const read = useCallback(async () => {
    const sitting = newest.current.followed;
    if (pressing.current) return null;
    const before = presses.current;
    const answer = sitting === null ? await readSetup(frameId) : await stayInSetup(frameId, { sitting_id: sitting });
    if (before === presses.current && answer.ok) take(answer.view);
    return null;
  }, [frameId, take]);
  const sitting = view?.sitting ?? null;
  const following = followed !== null && sitting?.sitting_id === followed;
  usePolledRead(read, {
    cadenceMs: !following ? IDLE_MS : sitting?.shown === false ? WAITING_MS : OPEN_MS, skip: !shown, initial: null,
  });

  const press = useCallback(async (send: () => Promise<SetupRead>, follow: boolean) => {
    if (pressing.current) return;
    pressing.current = true;
    presses.current += 1;
    setBusy(true);
    setProblem(null);
    let answer = await send();
    const opened = follow && answer.ok ? answer.view.sitting : null;
    if (left.current && opened !== null) {          // the page was left meanwhile: nobody follows this tool
      pressing.current = false;
      void stopSetup(frameId, { sitting_id: opened.sitting_id });
      return;
    }
    const under = opened?.sitting_id ?? newest.current.followed;
    if (stopping.current && under !== null) answer = await stopSetup(frameId, { sitting_id: under });
    stopping.current = false;
    pressing.current = false;
    setBusy(false);
    if (!answer.ok) {
      setProblem(answer.error);
      if (answer.error === "steps_changed") void read();     // it says how they stand now
      return;
    }
    if (follow) {
      newest.current.followed = opened?.sitting_id ?? null;
      setFollowed(newest.current.followed);
      setEnded(null);
    }
    take(answer.view);
  }, [frameId, read, take]);

  const open = useCallback((tool: ToolId) => { void press(() => openSetup(frameId, { tool }), true); }, [frameId, press]);
  const carryOn = useCallback(() => {
    newest.current.followed = newest.current.view?.sitting?.sitting_id ?? null;
    setFollowed(newest.current.followed);
    setEnded(null);
  }, []);
  const answer = useCallback((given: Answer) => {
    const at = newest.current.view?.sitting;
    if (at == null) return;
    void press(() => answerSetup(frameId, { sitting_id: at.sitting_id, sequence: at.sequence, answer: given }), false);
  }, [frameId, press]);
  const stop = useCallback(() => {
    if (pressing.current) {
      stopping.current = true;
      return;
    }
    const id = newest.current.followed;
    if (id !== null) void press(() => stopSetup(frameId, { sitting_id: id }), false);
  }, [frameId, press]);
  const hold = useCallback((change: HoldChange) => { void press(() => holdPicture(frameId, change), false); }, [frameId, press]);
  const changeSteps = useCallback((to: "newer" | "back") => {
    const steps = newest.current.view?.steps;
    if (steps == null) return;
    const number = to === "newer" ? steps.newer?.number : steps.number;
    if (number !== undefined) void press(() => (to === "newer" ? takeNewSteps : goBackSteps)(frameId, { number }), false);
  }, [frameId, press]);

  // Leaving the page closes the tool (React may mount twice in development: only a page that stays gone has left).
  const leaving = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => {
    if (!shown) return undefined;
    clearTimeout(leaving.current);
    left.current = false;
    const held = newest.current;
    return () => {
      leaving.current = setTimeout(() => {
        left.current = true;
        const id = held.followed;
        if (id === null) return;
        held.followed = null;
        setFollowed(null);
        void stopSetup(frameId, { sitting_id: id });
      }, LEFT_MS);
    };
  }, [frameId, shown]);

  return { view, following, busy, problem, ended, open, carryOn, answer, stop, hold, changeSteps };
}
