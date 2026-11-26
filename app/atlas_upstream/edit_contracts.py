from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, model_validator


class EditSlot(BaseModel):
    slot_id: str = Field(pattern=r"^SLOT_\d{2}$")
    name: str = Field(min_length=1, max_length=100)
    kind: str = "scene"
    bbox: tuple[int, int, int, int]
    z_index: int = 0
    style: str = Field(default="保持原位设计效果、背景与构图比例", max_length=1800)
    pose: Literal["reference", "redesign"] = "reference"
    background: Literal["template_design", "reference"] = "template_design"
    protected_boxes: list[tuple[int, int, int, int]] = Field(
        default_factory=list, max_length=40
    )
    confidence: float = Field(default=1, ge=0, le=1)


class EditDocument(BaseModel):
    document_id: str = Field(pattern=r"^[a-f0-9]{12}$")
    name: str = "设计模板"
    version: int = Field(default=1, ge=1)
    width: int = Field(gt=0, le=8192)
    height: int = Field(gt=0, le=8192)
    slots: list[EditSlot] = Field(default_factory=list, max_length=99)
    reviewed: bool = False
    reference_bindings: dict[str, str] = Field(default_factory=dict, max_length=99)

    @model_validator(mode="after")
    def geometry(self):
        ids = set()
        for slot in self.slots:
            if slot.slot_id in ids:
                raise ValueError("槽位 ID 重复")
            ids.add(slot.slot_id)
            for x, y, w, h in [slot.bbox, *slot.protected_boxes]:
                if (
                    min(x, y) < 0
                    or min(w, h) <= 0
                    or x + w > self.width
                    or y + h > self.height
                ):
                    raise ValueError(f"{slot.slot_id} 框选或保护区域越界")
        if any(key not in ids for key in self.reference_bindings):
            raise ValueError("参考绑定包含已删除槽位")
        return self


class PrepareRequest(BaseModel):
    document_id: str = Field(pattern=r"^[a-f0-9]{12}$")
    version: int
    mode: Literal["quick", "precise"]
    bindings: dict[str, str | list[str]] = Field(min_length=1, max_length=99)
    concurrency: int = Field(default=4, ge=1, le=4)
    provider_id: str = "shiying"
    model: str = ""
    resolution: Literal["2K", "4K"] = "2K"
    adaptive_resolution: bool = False
    auto_apply: bool = False
    mask_ids: dict[str, str] = Field(default_factory=dict, max_length=99)


class RetryRequest(BaseModel):
    group_ids: list[str] = Field(min_length=1)
    acknowledge_uncertain: bool = False
