import type { Meta, StoryObj } from "@storybook/react-vite";

import { scenePhotoLines, scenePhotoLinesFrom } from "./domain/scene-photo-lines";
import { PhotosStep } from "./SceneSteps.jsx";

/** Show/PhotosStep: a Scene's Photos step, where a cause in its photos is said and put right. */
const AT = 1_791_902_400;
const issue = (code: string, frame: string | null, source_ref: string | null = null) =>
  ({ code, target: frame === null ? null : `frame:${frame}`, scene_id: "evening", run_id: "r", source_ref, reason: null });
const planned = {
  readAt: AT,
  inventory: { frames: [{ id: "kitchen", name: "Kitchen" }, { id: "hall", name: "Hall" }] },
  planning: { since: AT - 1800, issues: [
    issue("no_photo_free", "kitchen"), issue("no_eligible_candidates", "hall"), issue("asset_preparation_failed", "hall", "holidays")] },
};
const ignore = () => {};

const meta = {
  title: "Show/PhotosStep",
  component: PhotosStep,
  args: {
    value: { mode: "query", sourceRefs: [], targets: ["kitchen", "hall"] }, patch: ignore, sources: [], onNewSource: ignore, fit: null,
    problems: { idFor: (key: string) => key, reasonFor: () => null, touch: ignore } as never,
    sourceReadiness: { chosen: [], check: null, onManage: ignore } as never,
    lines: scenePhotoLines(planned, "evening"), linesFrom: scenePhotoLinesFrom(planned),
  } as never,
} satisfies Meta<typeof PhotosStep>;

export default meta;
type Story = StoryObj<typeof meta>;

/** The last planning pass left two of the Scene's Frames without a photo. */
export const NoPhotoForAFrame: Story = {};
