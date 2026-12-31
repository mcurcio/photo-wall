import React from "react";

import { frameLabel } from "./domain/fed-frame.ts";
import { frameChip, frameStatusIn } from "./domain/frame-status.ts";
import { project } from "./projection.js";

/**
 * Unplaced tray (Bead 1 read-only tracer; Bead 11 drag-out + delete).
 *
 * Lists the legacy origin-stacked / geometry-less frames across every Surface,
 * keyed by frame id and labelled by name, each selectable via `onSelect`.
 * These are frames the old flat UI created at `wall`/(0,0); rather than piling
 * them at the origin on the plan they surface here as an entry state (design
 * §1/§6, J3), from which the operator drags them onto the plan (PATCH, giving
 * them distinct geometry so they leave the tray) or removes them (DELETE).
 *
 * Membership is derived from the SAME `project()` routing the plan uses — the
 * tray shows exactly the frames the projection sends to `unplaced`, so the plan
 * and tray can never disagree about a frame's fate.
 *
 * SELECT-ONLY BY DEFAULT (console DDD §61). Without `edit` an entry only selects
 * (on the Wall's daily face it opens the Frame's page). This module imports
 * no write module; Edit layout (LayoutEditor.jsx) passes the writes as `edit`.
 *
 * DRAG-OUT (Bead 11, design J3/§12; Edit layout only): a pointer press on a tray
 * entry starts a drag whose frame id is recorded by `edit.dragStart`; releasing
 * over the plan is handled by {@link Plan}'s pointer-up, which PATCHes a distinct
 * position. A press-release ON the entry (no drag onto the plan) stays a plain
 * click and selects the frame.
 *
 * DELETE (Bead 11; slice 2 §7; Edit layout only): each entry carries a Delete
 * control calling `edit.deleteFrame`, which opens the one confirmation dialog
 * LayoutEditor owns; `edit.status` (its status line and dialog) renders at the
 * tray's top level.
 *
 * Each entry also states the frame's health from the one classifier
 * (health.js), the same label its plan tile would show once placed.
 *
 * @typedef {{dragStart: (frameId: string) => void,
 *            deleteFrame: (event: {currentTarget: Element}, frameId: string) => void,
 *            status: React.ReactNode}} TrayEdit
 *
 * @param {{snapshot: object|null, onSelect: (frameId: string) => void,
 *          edit?: TrayEdit|null}} props
 */
export function UnplacedTray({ snapshot, onSelect, edit = null }) {
  const frames = snapshot?.inventory?.frames ?? [];
  const surfaces = [...new Set(frames.map((frame) => frame.surface_id))];
  // The tray is cross-Surface; union each Surface's projected `unplaced` ids.
  // The viewport is irrelevant to the routing decision, so any value works.
  const unplacedIds = surfaces.flatMap(
    (surfaceId) => project(frames, surfaceId, { width: 1, height: 1 }).unplaced,
  );

  // Every Frame hangs on the plan: nothing to say. While a drag or a delete can report here, it stays.
  if (unplacedIds.length === 0 && edit === null) return null;
  return (
    <section className="tray" role="group" aria-label="Unplaced frames">
      <h2 className="tray__title">Unplaced frames</h2>
      {unplacedIds.length > 0 && (
        <ul className="tray__list">
          {unplacedIds.map((id) => {
            const health = frameChip(frameStatusIn(snapshot, id));
            return (
              <li key={id}>
                <button
                  type="button"
                  className="tray__item"
                  onPointerDown={edit === null ? undefined : () => edit.dragStart(id)}
                  onClick={() => onSelect(id)}
                >
                  {frameLabel(snapshot, id)}
                </button>
                <span className={`tray__health health--${health.severity}`}>
                  {health.label}
                </span>
                {edit !== null && (
                  <button
                    type="button"
                    className="tray__delete"
                    onClick={(event) => edit.deleteFrame(event, id)}
                  >
                    {`Delete frame ${frameLabel(snapshot, id)}`}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {edit?.status}
    </section>
  );
}
