"""图片创作的多区域选区、推理裁片和原图合成。"""
from __future__ import annotations

import base64
import io
import re
from typing import Literal

from fastapi import HTTPException
from PIL import Image, ImageChops, ImageFilter
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .qwen_workflow import decode_reference, generation_size


class EditRegion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=1200)
    mask: str = Field(max_length=4 * 1024 * 1024)
    feather: int = Field(default=2, ge=0, le=16)
    opacity: int = Field(default=100, ge=0, le=100)
    references: list[str] = Field(default_factory=list, max_length=14)


class LocalEditRequest(BaseModel):
    source_image_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    model: Literal["minimax-image", "qwen-image-2.1", "zimage"] = "minimax-image"
    regions: list[EditRegion] = Field(min_length=1, max_length=8)

    @field_validator("regions")
    @classmethod
    def limit_payload(cls, regions):
        if sum(len(region.mask) + sum(map(len, region.references)) for region in regions) > 64 * 1024 * 1024:
            raise ValueError("选区和参考图合计超过容量限制，请减少参考图")
        return regions


class LayerSetting(BaseModel):
    index: int = Field(ge=0, lt=8)
    opacity: int = Field(default=100, ge=0, le=100)


class LocalCompositeRequest(BaseModel):
    layers: list[LayerSetting] = Field(max_length=8)
    save: bool = False

    @field_validator("layers")
    @classmethod
    def unique_indices(cls, layers):
        if len({layer.index for layer in layers}) != len(layers):
            raise ValueError("同一图层只能合成一次")
        return layers


def png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def prepare_regions(regions, size, model):
    reference_limit = {"minimax-image": 14, "qwen-image-2.1": 1, "zimage": 0}[model]
    prepared = []
    for index, region in enumerate(regions, 1):
        try:
            if len(region.references) > reference_limit:
                raise ValueError(f"当前模型每个修改点支持最多 {reference_limit} 张额外参考图")
            encoded = region.mask.removeprefix("data:image/png;base64,")
            with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True)), formats=["PNG"]) as image:
                if image.size != size:
                    raise ValueError("蒙版必须与原图尺寸一致")
                mask = image.convert("L")
            if not mask.getbbox():
                raise ValueError("请先框选或涂抹修改范围")
            references = [decode_reference(value, max_short_edge=1536) for value in region.references]
        except (ValueError, OSError, Image.DecompressionBombError, HTTPException) as error:
            raise HTTPException(422, f"修改点 {index}：{getattr(error, 'detail', str(error))}") from error
        metadata = {"prompt": region.prompt, "feather": region.feather,
                    "opacity": region.opacity, "reference_count": len(references)}
        prepared.append((metadata, png(mask), references))
    return prepared


def context_box(bounds, size):
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    padding = max(48, round(max(width, height) * .12))

    def axis(start, end, limit, wanted):
        length = min(limit, wanted)
        offset = max(0, min(limit - length, (start + end - length) // 2))
        return offset, offset + length

    crop_width = max(256, width + 2 * padding, (height + 2 * padding) // 3)
    crop_height = max(256, height + 2 * padding, (width + 2 * padding) // 3)
    left, right = axis(left, right, size[0], crop_width)
    top, bottom = axis(top, bottom, size[1], crop_height)
    return left, top, right, bottom


def selection_guide(source, mask, size):
    photo = source.resize(size, Image.Resampling.LANCZOS)
    selected = mask.resize(size, Image.Resampling.BILINEAR).point(lambda value: 255 if value else 0)
    contour = ImageChops.subtract(selected.filter(ImageFilter.MaxFilter(7)), selected)
    guide = Image.composite(Image.new("RGBA", size, "#f32781"), photo, contour)
    return png(guide)


def apply_layer(result, patch, box, opacity):
    original = result.crop(box)
    mask = patch.getchannel("A")
    if opacity != 100:
        mask = mask.point(lambda value: round(value * opacity / 100))
    # 图层只替换颜色，合成继承底图原有透明度。
    patch.putalpha(original.getchannel("A"))
    result.paste(Image.composite(patch, original, mask), box)


def composite_layers(directory, regions, layers):
    with Image.open(directory / "0.png") as source:
        result = source.convert("RGBA")
    for layer in layers:
        if layer.index >= len(regions):
            raise HTTPException(422, "图层不存在")
        box = tuple(regions[layer.index]["box"])
        with Image.open(directory / f"local-patch-{layer.index}.png") as saved:
            apply_layer(result, saved.convert("RGBA"), box, layer.opacity)
    return png(result)


def generate_regions(source, directory, regions, family, generate):
    with Image.open(io.BytesIO(source)) as image:
        result = image.convert("RGBA")
    prompts = []
    for index, region in enumerate(regions):
        with Image.open(directory / f"local-mask-{index}.png") as mask:
            box = context_box(mask.getbbox(), result.size)
            # 羽化约束在选区内，合成时不改变蒙版外的原图 RGBA。
            selected = mask.crop(box)
        alpha = selected
        if region["feather"]:
            alpha = ImageChops.darker(alpha, alpha.filter(ImageFilter.GaussianBlur(region["feather"])))
        original = result.crop(box)
        count = region["reference_count"]
        assets = [(directory / f"local-reference-{index}-{i}.png").read_bytes() for i in range(count)]
        description = region["prompt"]
        full_crop = selected.getextrema() == (255, 255)
        if family == "minimax-image":
            from .minimax_image_workflow import generation_size as minimax_size

            sample_size = minimax_size(*original.size)
            guide_scale = min(1, 1536 / max(original.size))
            guide_size = tuple(max(1, round(side * guide_scale)) for side in original.size)
            references = [png(original), *assets]
            if not full_crop:
                references.append(selection_guide(original, selected, guide_size))
            statement = "；".join(f"参考素材 {i} 对应 <Picture {i + 1}>" for i in range(1, count + 1))
            description = re.sub(r"参考图\s*(\d+)", lambda match: f"参考素材 {match[1]}", description)
            instruction = "以 <Picture 1> 为底图。"
            if not full_crop:
                instruction += (
                    f"<Picture {len(references)}> 只用于定位，只编辑粉色轮廓包围的区域。"
                    "保持区域内未要求修改的背景，输出不要画出定位轮廓。"
                )
            instruction += statement
        else:
            sample_size = generation_size(*original.size, max_pixels=1024 * 1024, max_edge=1536)
            references = [png(original.resize(sample_size, Image.Resampling.LANCZOS)), *assets]
            instruction = "编辑输入裁片中靠近中心的目标，保留裁片原有构图。"
            if family == "qwen21":
                instruction = "以第一张图为底图。"
                if not full_crop:
                    references.append(selection_guide(original, selected, sample_size))
                    instruction += "最后一张图只用于定位。只编辑粉色轮廓包围的区域，保留其中未要求修改的背景，输出不要画出轮廓。"
                if assets:
                    instruction += "第二张图是修改所需的参考素材。"
        prompt = instruction + "\n保持原有构图、镜头、透视和光线，输出完整裁片。\n修改要求：" + description
        prompts.append(prompt)
        raw = generate(index, prompt, sample_size, references)
        with Image.open(io.BytesIO(raw)) as generated:
            patch = generated.convert("RGBA").resize(original.size, Image.Resampling.LANCZOS)
        patch.putalpha(alpha)
        patch.save(directory / f"local-patch-{index}.png", format="PNG")
        region["box"] = list(box)
        apply_layer(result, patch, box, region["opacity"])
    return png(result), "\n\n".join(prompts)
