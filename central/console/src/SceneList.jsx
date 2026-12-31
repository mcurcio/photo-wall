import React from "react";

import { apiWrite } from "./apiWrite.js";
import { editableDraft, normalizeScene, UNAUTHORABLE_REASON } from "./authoring.js";
import { useConfirm } from "./ConfirmAction.jsx";
import { SceneCard, useScenePhotos } from "./domain/scene-card.tsx";
import { LIVE_PHASES } from "./join.js";
import { Note } from "./patterns/fact-row.tsx";
import { MediaCardList, MediaCardListItem } from "./patterns/media-card.tsx";
import { cycleWording } from "./showState.js";
import { SCENE, SCHEDULE, scene as sceneWords, schedule, scheduleName } from "./showWords.js";
import { Button } from "./ui/button.tsx";
import { Inline } from "./ui/stack.tsx";

const EMPTY = [];

/**
 * The stored Scenes as cards of their photos (pass 2 slice 3 §13; flow design §7): each named `Scene X`,
 * with what feeds it (live Sources and hand-picked items), the Frames it plays on by name, its cycle and
 * loop wording, and the Programs that name it; a "Playing" chip while a Run of it is live. How a Frame is
 * doing is Home's and the Now page's to say, not the library's. Every fact is read from the served runtime payload (`definitions`,
 * `programs`, `current.runs`).
 *
 * Actions: Edit, offered only when the console can save the Scene back without loss
 * (authoring.js `editableDraft`; otherwise withheld with the reason); Show now,
 * Schedule it, and guarded Delete. Edit is disabled while
 * `editDisabled` (the Scene flow's write is in flight: its draft is held).
 *
 * @param {{snapshot: object|null, editDisabled?: boolean,
 *          onEdit: (sceneId: string, event: React.MouseEvent) => void,
 *          onShowNow: (sceneId: string) => void,
 *          onSchedule: (sceneId: string) => void}} props
 */
export function SceneList({ snapshot, editDisabled = false, onEdit, onShowNow, onSchedule, onDeleted, editingId = null, editingDirty = false }) {
  const runtime = snapshot?.runtime;
  const scenes = Object.values(runtime?.definitions ?? {});
  const programs = Object.values(runtime?.programs ?? {});
  const live = (runtime?.current?.runs ?? []).filter((run) => LIVE_PHASES.has(run.phase));
  const photos = useScenePhotos(scenes, snapshot?.media?.sources ?? EMPTY);
  const { open, confirmation } = useConfirm(null, (_result, request) => onDeleted?.(request.sceneId));
  if (scenes.length === 0) {
    return <>
      <p className="scene-list__empty">No Scenes yet.</p>
      {confirmation("scene-list__status")}
    </>;
  }
  const remove = (event, scene) => {
    const id = scene.scene_id;
    const programsForScene = programs.filter((program) => program.scene_id === id);
    const runsForScene = live.filter((run) => run.scene_id === id);
    const containsScene = (candidate) => candidate.children?.some?.((child) =>
      child.scene?.scene_id === id || containsScene(child.scene)) ?? false;
    const parents = scenes.filter((candidate) => candidate.scene_id !== id && containsScene(candidate));
    const editingThisDirty = editingId === id && editingDirty;
    const dependentNames = [
      ...programsForScene.map((item) => schedule("named", { name: item.name })),
      ...(runtime?.default_scene?.scene_id === id ? ["the Default Scene"] : []),
      ...runsForScene.map((item) => `active Run ${item.run_id}`),
      ...parents.map((item) => `stored Scene ${item.scene_id}`),
    ];
    const impacts = dependentNames.length ? ` Current references: ${dependentNames.join(", ")}.` : " The server will check for other references before deleting it.";
    open(event, {
      key: `delete-scene:${id}:${scene.revision}`,
      sceneId: id,
      title: `Delete Scene ${id}?`,
      confirmLabel: "Confirm delete",
      body: <>
        <p>{`This removes Scene ${id} from future choices. It never stops a Run.${editingThisDirty ? ` Your unsaved edits to Scene ${id} will be discarded.` : ""}`}</p>
        <p>{`Deletion is refused while stored work refers to it.${impacts}`}</p>
      </>,
      run: async () => {
        const result = await apiWrite(`/v1/operator/scenes/${encodeURIComponent(id)}?expected_revision=${scene.revision}`, { method: "DELETE" });
        if (result.ok) return { state: "done", message: `Scene ${id} deleted.` };
        if (result.error === "scene_revision_conflict" || result.error === "scene_missing") return { state: "changed", message: result.error === "scene_missing" ? `Scene ${id} no longer exists; refresh the list.` : `Scene ${id} changed since this card was loaded. Review the refreshed Scene before retrying.` };
        if (result.error === "scene_in_use") {
          const ids = result.data ?? {};
          const names = [
            ...(ids.program_ids ?? []).map((value) => schedule("named", { name: scheduleName(runtime, value) })),
            ...(ids.default_scene ? ["the Default Scene"] : []),
            ...(ids.run_ids ?? []).map((value) => `Run ${value}`),
            ...(ids.queued_activation_ids ?? []).map((value) => `queued activation ${value}`),
            ...(ids.scene_ids ?? []).map((value) => `stored Scene ${value}`),
          ];
          return { state: "refused", message: names.length ? `Still referenced by ${names.join(", ")}. Remove or edit that work before deleting Scene ${id}.` : `Scene ${id} is still in use. Remove its references before deleting it.` };
        }
        return { state: "refused", message: `Could not delete Scene ${id}: ${result.error ?? result.status}.` };
      },
    });
  };
  return (
    <>
      <MediaCardList label="Saved Scenes">
        {scenes.map((scene) => (
          <MediaCardListItem key={scene.scene_id}>
            <StoredScene
              scene={scene}
              snapshot={snapshot}
              photos={photos(scene)}
              usedBy={programs.filter((program) => program.scene_id === scene.scene_id)}
              running={live.some((run) => run.scene_id === scene.scene_id)}
              editDisabled={editDisabled}
              onEdit={onEdit}
              onShowNow={onShowNow}
              onSchedule={onSchedule}
              onDelete={remove}
            />
          </MediaCardListItem>
        ))}
      </MediaCardList>
      {confirmation("scene-list__status")}
    </>
  );
}

/** One stored Scene: its card (domain/scene-card.tsx) with how it plays, what uses it, and its actions. */
function StoredScene({ scene, snapshot, photos, usedBy, running, editDisabled, onEdit, onShowNow, onSchedule, onDelete }) {
  const id = scene.scene_id;
  const editable = editableDraft(scene) !== null;
  return (
    <SceneCard
      scene={scene}
      snapshot={snapshot}
      photos={photos}
      playing={running}
      actions={[
        { label: SCENE.scheduleIt, onAction: () => onSchedule(id) },
        { label: SCENE.delete, onAction: (from) => onDelete(from, scene) },
      ]}
      more={[
        cycleWording(scene) ?? schedule("untilItEnds", { seconds: Number(normalizeScene(scene).cycle_seconds) }),
        usedBy.length > 0
          ? schedule("namedMany", { names: usedBy.map((program) => program.name).join(", ") })
          : SCHEDULE.none,
      ]}
    >
      {!editable && <Note>{`Edit unavailable: ${UNAUTHORABLE_REASON}`}</Note>}
      <Inline>
        <Button aria-label={sceneWords("showCard", { id })} onClick={() => onShowNow(id)}>{SCENE.showNow}</Button>
        {editable && (
          <Button aria-label={`Edit Scene ${id}`} disabled={editDisabled} onClick={(event) => onEdit(id, event)}>Edit</Button>
        )}
      </Inline>
    </SceneCard>
  );
}
