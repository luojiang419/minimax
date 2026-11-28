from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class SlotKind(StrEnum):
    PERSON = "person"
    PRODUCT = "product"
    FABRIC = "fabric"
    SCENE = "scene"


class Anchor(StrEnum):
    FEET = "feet"
    CENTER = "center"
    WAIST = "waist"
    TOP_LEFT = "top_left"


class Canvas(BaseModel):
    width: Annotated[int, Field(gt=0)]
    height: Annotated[int, Field(gt=0)]


class Slot(BaseModel):
    slot_id: str = Field(pattern=r"^SLOT_\d{2}$")
    element_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: SlotKind
    bbox: tuple[int, int, int, int]
    anchor: Anchor
    fit: Literal["cover", "contain"] = "cover"
    z_index: int = 0
    mask_path: str | None = None
    repair_mask_path: str | None = None
    feather_px: Annotated[float, Field(ge=0, le=32)] = 2.0
    grow_px: Annotated[int, Field(ge=-32, le=32)] = 1

    @field_validator("bbox")
    @classmethod
    def validate_bbox(cls, value: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        x, y, width, height = value
        if x < 0 or y < 0 or width <= 0 or height <= 0:
            raise ValueError("bbox 必须是非负坐标和正尺寸")
        return value


class SceneGraph(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    template_id: str = Field(min_length=1)
    version: Annotated[int, Field(gt=0)]
    canvas: Canvas
    base_image: str
    slots: list[Slot]

    @model_validator(mode="after")
    def validate_slots(self) -> "SceneGraph":
        seen: set[str] = set()
        for slot in self.slots:
            if slot.slot_id in seen:
                raise ValueError(f"重复槽位：{slot.slot_id}")
            seen.add(slot.slot_id)
            x, y, width, height = slot.bbox
            if x + width > self.canvas.width or y + height > self.canvas.height:
                raise ValueError(f"槽位越界：{slot.slot_id}")
        return self

    def slot(self, slot_id: str) -> Slot:
        for item in self.slots:
            if item.slot_id == slot_id:
                return item
        raise KeyError(f"未知槽位：{slot_id}")


class LoadedScene(BaseModel):
    scene: SceneGraph
    scene_path: Path

    model_config = {"arbitrary_types_allowed": True}

    def resolve(self, relative_path: str) -> Path:
        return (self.scene_path.parent / relative_path).resolve()
