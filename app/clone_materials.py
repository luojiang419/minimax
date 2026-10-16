"""克隆统一素材请求与工作台共享的可选助手优化，不推断人物或物体分类。"""

from __future__ import annotations

import base64
import io
import re
import subprocess

from PIL import Image, ImageOps

from . import prompt_optimizer
from .clone_depth_runtime import find_tool
from .config import ROOT_DIR


def validate_material_request(manager, request: dict) -> list[dict]:
    if request.get("reference_mode") != "prompt_video":
        raise ValueError("统一素材克隆需要原视频提示词参考模式")
    context = manager.resolve_reference(request)
    ids = request.get("reference_images", [])
    if not isinstance(ids, list) or len(ids) > 9 or any(not isinstance(aid, str) for aid in ids):
        raise ValueError("参考图片应为列表，最多 9 张")
    if len(set(ids)) != len(ids):
        raise ValueError("参考素材不能重复")
    request["reference_images"] = list(ids)
    source = manager.asset(context["source_id"], "video")
    manifest = [{"id": source["id"], "kind": "Video", "number": 1, "tag": "<Video 1>",
                 "name": source.get("name", "参考视频"), "duration": context["duration"], "role": "edit_source"}]
    for index, aid in enumerate(ids, 1):
        asset = manager.asset(aid, "image")
        manifest.append({"id": aid, "kind": "Picture", "number": index, "tag": f"<Picture {index}>",
                         "name": asset.get("name", f"参考图 {index}")})
    for key in ("prompt", "user_prompt"):
        text = request.get(key, request.get("prompt", ""))
        if not isinstance(text, str) or not text.strip():
            raise ValueError("请输入提示词，可使用 @ 引用素材并描述需求")
        if len(text) > 7000:
            raise ValueError("提示词超过 7000 字符")
        validate_material_references(text, manifest)
    return manifest


def validate_material_references(text: str, manifest: list[dict]) -> None:
    if "[已移除素材：" in text:
        raise ValueError("提示词包含已移除素材，请删除失效引用或重新选择素材")
    available = {item["tag"] for item in manifest}
    for match in re.finditer(r"<(Picture|Video|Audio)\s+(\d+)>", text, re.IGNORECASE):
        kind = match[1].capitalize()
        tag = f"<{kind} {int(match[2])}>"
        if tag not in available:
            raise ValueError(f"{tag} 没有对应的已上传素材")


def _image_data(path) -> str:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1536, 1536))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _assistant_visuals(manager, request: dict, manifest: list[dict]) -> dict:
    images = []
    for item in manifest:
        if item["kind"] == "Picture":
            asset = manager.asset(item["id"], "image")
            images.append({"tag": item["tag"], "name": item["name"],
                           "dataUrl": _image_data(manager.folder(item["id"]) / asset["file"])})
    source = manager.asset(request["source_id"], "video")
    start, end = request["start"], request["end"]
    frames = []
    for relative in (0, (end - start) / 2, max(0, end - start - .05)):
        command = [find_tool(ROOT_DIR, "ffmpeg") or "ffmpeg", "-v", "error", "-ss", str(start + relative),
                   "-i", str(manager.folder(source["id"]) / source["file"]), "-frames:v", "1",
                   "-vf", "scale=768:768:force_original_aspect_ratio=decrease", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"]
        result = subprocess.run(command, capture_output=True, check=True, timeout=30,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not result.stdout:
            raise ValueError("参考视频抽帧失败")
        frames.append({"tag": "<Video 1>", "name": source.get("name", "参考视频"), "timeSeconds": relative,
                       "dataUrl": "data:image/jpeg;base64," + base64.b64encode(result.stdout).decode("ascii")})
    return {"images": images, "videoFrames": frames}


def compile_material_prompt(manager, request: dict) -> dict:
    manifest = validate_material_request(manager, request)
    prepared = {"prompt": request["prompt"], "mode": "references",
                "duration": request.get("output_duration", request["end"] - request["start"]),
                "manifest": manifest, "assets": "\n".join(f"{item['tag']}：{item['name']}" for item in manifest)}
    # 原文仍在 user_prompt；编译使用规范化引用，避免把“图片1”别名重新传给 H3。
    # 未配置助手时不解码素材、不启动模型。
    try:
        enabled = bool(prompt_optimizer.load_assistant_providers())
    except ValueError as exc:
        result = prompt_optimizer.passthrough_prompt(prepared)
        result['optimizer']['warning'] = f'AI 助手配置不可用，已使用原始提示词：{exc}'
        return {**result, 'manifest': manifest}
    if not enabled:
        return {**prompt_optimizer.passthrough_prompt(prepared), "manifest": manifest}
    try:
        prepared.update(_assistant_visuals(manager, request, manifest))
        result = prompt_optimizer.optimize_preferred_prompt(prepared)
        if result.get("plan", {}).get("prompt_fallback"):
            result = prompt_optimizer.passthrough_prompt(prepared)
            result["optimizer"]["warning"] = "AI 助手提示词未通过质检，已使用原始提示词"
        validate_material_references(result["prompt"], manifest)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        result = prompt_optimizer.passthrough_prompt(prepared)
        result["optimizer"]["warning"] = f"AI 助手暂不可用，已使用原始提示词：{exc}"
    return {**result, "manifest": manifest}
