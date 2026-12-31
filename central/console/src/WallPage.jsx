import React, { useMemo, useState } from "react";

import { ToFinish, WallFrames } from "./domain/wall-frames.tsx";
import { RenameWallDialog } from "./domain/wall-name.tsx";

import { nameWall } from "./framesApi.js";

import { Guidance } from "./Guidance.jsx";
import { LayoutEditor } from "./LayoutEditor.jsx";
import { FramePage } from "./pages/frame-page.tsx";
import { Plan } from "./Plan.jsx";
import { DEFAULT_TAB } from "./routes.js";
import { UnplacedTray } from "./UnplacedTray.jsx";
import { useMutate } from "./useMutate.js";
import { Note } from "./patterns/fact-row.tsx";
import { Button } from "./ui/button.tsx";
import { Field } from "./ui/field.tsx";
import { Select } from "./ui/select.tsx";
import { Inline, Stack } from "./ui/stack.tsx";
import { usePhone } from "./ui/use-phone.ts";
import { wallUnfinished } from "./unfinished.js";

/**
 * @typedef {import("./routes.js").Route} Route
 * @typedef {import("./wallState.js").WallMemory} WallMemory
 */

/**
 * The Wall page (#/wall, #/wall/frames/<id>/<tab>, #/wall/layout; console DDD §61).
 *
 * THE DAILY FACE (#/wall) holds no write (G3): the first-run Guidance (with no Frames), the
 * To finish list, the wall (chosen when there are several) with **Edit layout** and **Rename wall**, the
 * read-only Plan (on a phone the wall's Frames as a list, domain/wall-frames.tsx) and the Unplaced tray. Plan and tray are rendered without `edit`, so a drag moves
 * nothing; one click (or Enter) on a Frame opens its page.
 *
 * A FRAME'S PAGE (#/wall/frames/<id>/<tab>) is pages/frame-page.tsx: every setting of one
 * Frame, one tab each (Overview, Position, Picture, Hardware). Opening it pushes a history
 * entry, so Back returns to the plan; switching tab REPLACES the entry.
 *
 * EDIT LAYOUT (#/wall/layout) is LayoutEditor.jsx, which owns every Plan and tray write;
 * its Done returns to the daily face.
 *
 * @param {{snapshot: object, refreshFailed: boolean, bootFacts: object|null, route: Route,
 *          hosts?: import("./fleetHosts.js").FleetHosts|null,
 *          navigate: (route: Route, options?: {replace?: boolean}) => void,
 *          memory: WallMemory}} props
 */
export function WallPage({ snapshot, refreshFailed, bootFacts, hosts = null, route, navigate, memory }) {
  const frames = snapshot?.inventory?.frames ?? [];
  const phone = usePhone();
  const mutate = useMutate();
  const [renaming, setRenaming] = useState(false);
  // Surfaces present in the snapshot, sorted for a deterministic default. A new
  // installation has no Frames to derive one from, but the first drag still
  // needs the registry's default Surface to create its first Frame.
  const surfaces = useMemo(
    () => {
      const existing = [...new Set(frames.map((frame) => frame.surface_id))].sort();
      return existing.length > 0 ? existing : ["wall"];
    },
    [frames],
  );
  const activeSurface =
    memory.surfaceId !== null && surfaces.includes(memory.surfaceId) ? memory.surfaceId : surfaces[0] ?? null;

  if (route.id !== undefined) {
    const frameId = route.id;
    return (
      <FramePage
        key={frameId}
        snapshot={snapshot}
        refreshFailed={refreshFailed}
        bootFacts={bootFacts}
        hosts={hosts}
        frameId={frameId}
        tab={route.tab ?? DEFAULT_TAB}
        onTab={(tab) => navigate({ section: "wall", id: frameId, tab }, { replace: true })}
        focusRequest={memory.focusRequest}
        onFocusDone={memory.clearFocus}
      />
    );
  }

  const walls = snapshot?.inventory?.walls ?? [];
  const wall = walls.find((each) => each.surface_id === activeSurface) ?? null;
  const wallWords = (surfaceId) => {
    const each = walls.find((one) => one.surface_id === surfaceId);
    return each === undefined ? surfaceId : [each.name, each.room].filter(Boolean).join(" · ");
  };
  // One wall: its name is said and there is nothing to choose.
  const which = surfaces.length > 1 ? (
    <Field label="Wall">
      <Select value={activeSurface} onChange={memory.setSurfaceId}
        options={surfaces.map((surface) => ({ value: surface, label: wallWords(surface) }))} />
    </Field>
  ) : wall !== null && <Note>{wallWords(activeSurface)}</Note>;

  if (route.mode === "layout") {
    return (
      <LayoutEditor
        snapshot={snapshot}
        surfaceId={activeSurface}
        filter={which}
        onDone={() => navigate({ section: "wall" })}
      />
    );
  }

  return (
    <div className="console__body">
      <div className="console__main">
        <Guidance
          snapshot={snapshot}
          onAddFirstFrame={() => navigate({ section: "wall", mode: "layout" })}
        />
        <Stack>
          <ToFinish snapshot={snapshot} steps={wallUnfinished(snapshot)} />
          <Inline>
            {which}
            <Button onClick={() => navigate({ section: "wall", mode: "layout" })}>Edit layout</Button>
            {wall !== null && <Button variant="ghost" onClick={() => setRenaming(true)}>Rename wall</Button>}
          </Inline>
          {phone ? <WallFrames snapshot={snapshot} surfaceId={activeSurface} /> : (
            <>
              <Plan snapshot={snapshot} surfaceId={activeSurface} selection={null} onSelect={memory.openFrame} />
              <UnplacedTray snapshot={snapshot} onSelect={memory.openFrame} />
            </>
          )}
        </Stack>
        {renaming && wall !== null && (
          <RenameWallDialog wall={wall} onClose={() => setRenaming(false)}
            onSave={(next) => mutate(() => nameWall(wall.surface_id, next))} />
        )}
      </div>
    </div>
  );
}
