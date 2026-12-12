"""A Show now request body for tests that start a Scene through `POST /v1/operator/activations`
(central/show_now.py `ShowNowRequest`): every Frame of the Scene, until stopped, unless told
otherwise, as the Show now flow sends it with its starting choice (setting #85)."""
from __future__ import annotations

from typing import Any

from central.runtime import Scene


def scene_frame_ids(scene: Scene | dict[str, Any]) -> list[str]:
    """Every Frame `scene` reaches, at every depth, sorted (central/runtime.py `Scene.participants`)."""
    value = scene if isinstance(scene, Scene) else Scene.model_validate(scene)
    return sorted(target.removeprefix("frame:") for target in value.participants if target.startswith("frame:"))


def show_now_body(scene: Scene | dict[str, Any], activation_id: str, **more: Any) -> dict[str, Any]:
    """The request starting `scene` on all its Frames until stopped; `more` adds or replaces fields."""
    scene_id = scene.scene_id if isinstance(scene, Scene) else scene["scene_id"]
    return {"scene_id": scene_id, "activation_id": activation_id, "frame_ids": scene_frame_ids(scene),
            "end": {"kind": "until-stopped"}, **more}
