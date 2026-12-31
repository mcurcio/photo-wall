import { useEffect, useState } from "react";
import type * as React from "react";

import { sourcePool } from "../photoSourcesApi.js";
import { type CardChoice, MediaCard, MediaCardList, MediaCardListItem, type MosaicPhoto } from "../patterns/media-card";
import { sceneContentSummary } from "../sceneTargets.js";
import { PLAYING, scene as sceneWords } from "../showWords.js";
import { sourceName } from "../sourceNames.js";
import { counted } from "../sourceWords.js";
import { ChoiceGroup } from "../ui/choice-group";
import type { MenuItem } from "../ui/menu";
import { frameList } from "./fed-frame";
import { type ServedSource, mosaicOf } from "./source-card";
import type { SourcePoolViewData } from "./source-pool-view";
import { thumbnailHref } from "./thumbnail";

/** A stored Scene as the runtime serves it; only its id is read here (sceneTargets.js reads the rest). */
export interface ServedScene { scene_id: string }

/** A Scene's photos by its id: what it would show, from its first Photo source or its hand-picked photos;
 * null while they are not read (a read that failed included), which is not the same as none. */
export type ScenePhotos = (scene: ServedScene | undefined) => readonly MosaicPhoto[] | null;

/** A check's moment: it moves when a check ends, never while one reads on. */
function checkedAt(source: ServedSource | undefined): number | null {
  const check = source?.check;
  if (check == null || check.state === "never_checked") return null;
  return check.state === "complete" ? check.at : check.last_complete_at;
}

/**
 * The first photos of each Scene. Each Photo source is read once for the list that asks, however many of its
 * Scenes share it, and again only when a check of it completes: no timer.
 */
export function useScenePhotos(scenes: readonly ServedScene[], sources: readonly ServedSource[]): ScenePhotos {
  const [pools, setPools] = useState<Readonly<Record<string, readonly MosaicPhoto[]>>>({});
  const refs = [...new Set(scenes.flatMap((scene) => sceneContentSummary(scene).sourceRefs.slice(0, 1)))].sort();
  const key = JSON.stringify(refs.map((ref) => [ref, checkedAt(sources.find((source) => source.source_ref === ref))]));
  useEffect(() => {
    let current = true;
    for (const [ref] of JSON.parse(key) as [string, number | null][]) {
      void (sourcePool(ref) as Promise<{ ok: boolean; pool?: SourcePoolViewData }>).then((read) => {
        if (current && read.ok && read.pool) {
          const photos = mosaicOf(read.pool.items);
          setPools((before) => ({ ...before, [ref]: photos }));
        }
      });
    }
    return () => { current = false; };
  }, [key]);
  return (scene) => {
    const { sourceRefs, assetRefs } = sceneContentSummary(scene);
    const [ref] = sourceRefs;
    return ref !== undefined ? pools[ref] ?? null
      : assetRefs.slice(0, 4).map((id) => ({ key: id, src: thumbnailHref(id), alt: "A chosen photo" }));
  };
}

/** What feeds a Scene anywhere in it, in one line: "From favourites, garden · 3 chosen photos". */
export function sceneFeed(scene: ServedScene | undefined): string {
  const { sourceRefs, assetRefs } = sceneContentSummary(scene);
  const parts = [
    ...(sourceRefs.length > 0 ? [`From ${[...new Set(sourceRefs.map(sourceName))].join(", ")}`] : []),
    ...(assetRefs.length > 0 ? [counted(assetRefs.length, "chosen photo")] : []),
  ];
  return parts.join(" · ") || "No photos";
}

/** Frames by name in one line: "On Fireplace, Hall". */
export function onFrames(snapshot: object | null, frameIds: readonly string[]): string {
  return frameIds.length === 0 ? "On no Frame" : `On ${frameList(snapshot, frameIds)}`;
}

export interface SceneCardProps {
  scene: ServedScene;
  snapshot: object | null;
  /** null: not read. */
  photos: readonly MosaicPhoto[] | null;
  /** More lines under its Frames: how it plays, what uses it. */
  more?: readonly string[];
  /** It is playing now. */
  playing?: boolean;
  layout?: "tile" | "row";
  /** It is a choice in a form. */
  choice?: CardChoice;
  /** Its overflow actions. */
  actions?: readonly MenuItem[];
  /** Its everyday actions, or, while it is the choice, what is asked about it. */
  children?: React.ReactNode;
}

/** SceneCard: a stored Scene as a card of its photos: its name, what feeds it and the Frames it plays on. */
export function SceneCard({ scene, snapshot, photos, more = [], playing = false, layout, choice, actions, children }: SceneCardProps) {
  return (
    <MediaCard
      title={scene.scene_id}
      name={`Scene ${scene.scene_id}`}
      layout={layout}
      mosaic={photos ?? []}
      emptyText={layout === "row" || photos === null ? "" : undefined}
      line={sceneFeed(scene)}
      detail={[onFrames(snapshot, sceneContentSummary(scene).frames), ...more]}
      verdict={playing ? { severity: "ok", label: PLAYING.playing, receipt: null } : null}
      choice={choice}
      menu={actions && { label: sceneWords("menu", { id: scene.scene_id }), items: actions }}
      footer={children}
    />
  );
}

export interface SceneChoiceProps {
  /** The group's element id, where a problem sends the focus. */
  id: string;
  label: string;
  /** What is wrong with the choice. */
  reason?: string | null;
  snapshot: object | null;
  value: string;
  onChange: (sceneId: string) => void;
  /** About the chosen Scene, drawn under its card's words. */
  chosen?: React.ReactNode;
}

interface Served {
  runtime?: { definitions?: Readonly<Record<string, ServedScene>> };
  media?: { sources?: readonly ServedSource[] };
}

/** SceneChoice: choose one stored Scene by what it shows, not by its name in a list (Show now, a Schedule). */
export function SceneChoice({ id, label, reason = null, snapshot, value, onChange, chosen }: SceneChoiceProps) {
  const served = snapshot as Served | null;
  const scenes = Object.values(served?.runtime?.definitions ?? {}).sort((a, b) => (a.scene_id < b.scene_id ? -1 : 1));
  const photos = useScenePhotos(scenes, served?.media?.sources ?? []);
  return (
    <ChoiceGroup id={id} label={label} reason={reason} empty={scenes.length === 0 ? "No Scenes yet." : null}>
      <MediaCardList label="Scenes to choose from" rows>
        {scenes.map((scene) => (
          <MediaCardListItem key={scene.scene_id}>
            <SceneCard scene={scene} snapshot={snapshot} photos={photos(scene)} layout="row"
              choice={{ type: "radio", name: id, checked: scene.scene_id === value, value: scene.scene_id,
                label: `Choose Scene ${scene.scene_id}`, onChange: () => onChange(scene.scene_id) }}>
              {scene.scene_id === value ? chosen : null}
            </SceneCard>
          </MediaCardListItem>
        ))}
      </MediaCardList>
    </ChoiceGroup>
  );
}
