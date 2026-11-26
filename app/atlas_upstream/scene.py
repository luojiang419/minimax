from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from .schemas import LoadedScene, SceneGraph


def load_scene(path: str | Path) -> LoadedScene:
    scene_path = Path(path).resolve()
    payload = json.loads(scene_path.read_text(encoding="utf-8"))
    scene = SceneGraph.model_validate(payload)
    base_path = (scene_path.parent / scene.base_image).resolve()
    if not base_path.is_file():
        raise FileNotFoundError(f"模板底图不存在：{base_path}")
    expected = (scene.canvas.width, scene.canvas.height)
    with Image.open(base_path) as base:
        if base.size != expected:
            raise ValueError(f"模板尺寸 {base.size} 与 Scene Graph {expected} 不一致")
    for slot in scene.slots:
        if slot.mask_path:
            mask_path = (scene_path.parent / slot.mask_path).resolve()
            if not mask_path.is_file():
                raise FileNotFoundError(f"槽位 Mask 不存在：{mask_path}")
        if slot.repair_mask_path and not (scene_path.parent / slot.repair_mask_path).is_file():
            raise FileNotFoundError(f"槽位修补 Mask 不存在：{slot.repair_mask_path}")
        for value in (slot.mask_path, slot.repair_mask_path):
            if value:
                with Image.open(scene_path.parent / value) as mask:
                    if mask.size != expected:
                        raise ValueError(f"槽位 {slot.slot_id} Mask 尺寸必须为 {expected}")
    return LoadedScene(scene=scene, scene_path=scene_path)
