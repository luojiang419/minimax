"""可持久化图层：沿用局部补丁的原图、候选与修订历史。"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import time
import uuid
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile, Form
from PIL import Image, ImageChops, ImageDraw, ImageOps
from pydantic import BaseModel, Field

from . import edit_jobs as jobs, local_edits as local
from .edit_contracts import EditDocument
from .submission import region_mask, write_json

router = APIRouter()


class Layer(BaseModel):
    slot_id: str = Field(pattern=r"^SLOT_\d{2}$")
    visible: bool = True
    opacity: int = Field(default=100, ge=0, le=100)
    mask_kind: Literal["candidate", "rectangle", "ellipse", "painted"] = "candidate"
    mask_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{12}$")
    mask_enabled: bool = True


class LayersRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    layers: list[Layer] = Field(max_length=99)


class ApplyMany(BaseModel):
    expected_revision: int = Field(ge=0)
    candidate_ids: list[str] = Field(min_length=1, max_length=99)


class DeleteLayer(local.RevisionRequest):
    expected_document_version: int = Field(ge=1)


def activation_layers(state, candidates):
    settings = copy.deepcopy(state.get("layers", {}))
    order = max((item.get("order", 0) for item in settings.values()), default=-1)
    for item in candidates:
        sid = item["slot_id"]
        bbox = list(item["bbox"])
        config = settings.get(sid, {})
        if config.get("bbox") != bbox:
            config = {}
        if sid not in state["active"]:
            order += 1;config = {**config, "order": order}
        settings[sid] = {"opacity": 100, "mask_kind": "candidate", **config, "visible": True, "bbox": bbox}
    return settings


def mask_path(identifier, mid):
    # asset 校验文档与12位ID，文件路径不接受前端任意字符串。
    return local.asset(identifier, "layer-masks", mid).with_suffix(".png")


def effective_mask(identifier, sid, config, candidate=None, coherent=False):
    document = jobs.get_document(identifier)
    slot = local.slot_for(identifier, sid)
    allowed = region_mask(document, [slot])
    if config.get("bbox") != list(slot.bbox):
        config = {}
    kind = config.get("mask_kind", "candidate")
    if coherent and candidate is not None and kind == "candidate" and not config.get("mask_id") and config.get("mask_enabled") is not False:
        # 自动连贯图层的 alpha 已绑定原图与要求，不能再次裁回定位矩形。
        mask = candidate.copy()
        draw = ImageDraw.Draw(mask)
        for other in document.slots:
            for x, y, w, h in other.protected_boxes:
                draw.rectangle((x, y, x+w-1, y+h-1), fill=0)
        return mask
    if config.get("mask_enabled") is False:
        return allowed
    if config.get("mask_id"):
        mask = Image.open(mask_path(identifier, config["mask_id"])).convert("L")
    elif kind == "ellipse":
        mask = Image.new("L", allowed.size, 0)
        x,y,w,h = slot.bbox
        ImageDraw.Draw(mask).ellipse((x,y,x+w-1,y+h-1), fill=255)
    elif kind == "candidate" and candidate is not None:
        mask = candidate
    else:
        mask = allowed
    if mask.size != allowed.size:
        raise HTTPException(409, "图层蒙版尺寸不一致，请重新设置")
    return ImageChops.multiply(mask, allowed)


def preview_patch(identifier, sid, cid, config, layered=True):
    """缓存100%透明度补丁；拖动仅在浏览器混合，蒙版始终由正式合成规则裁定。"""
    document = jobs.get_document(identifier)
    out = local.asset(identifier, "candidates", cid)
    candidate = jobs.read(out / "status.json")
    bbox = list(local.slot_for(identifier, sid).bbox)
    if config.get("bbox") != bbox:
        config = {}
    stamp = {"candidate": cid, "slot": sid, "layered": layered,
             "composite_policy": candidate.get("composite_policy"),
             "bbox": bbox,
             "mask": {"kind": config.get("mask_kind", "candidate"), "id": config.get("mask_id"),
                      "enabled": config.get("mask_enabled", True)},
             "protected": [s.protected_boxes for s in document.slots]}
    key = hashlib.sha256(json.dumps(stamp, sort_keys=True).encode()).hexdigest()[:24]
    target = local.root(identifier) / "layer-previews" / (key + ".png")
    if not target.exists():
        alpha = Image.open(out / "alpha.png").convert("L")
        if layered:
            alpha = effective_mask(identifier, sid, config, alpha, coherent=candidate.get("composite_policy") == "coherent-auto-v1")
        else:
            draw = ImageDraw.Draw(alpha)
            for slot in document.slots:
                for x,y,w,h in slot.protected_boxes:
                    draw.rectangle((x,y,x+w-1,y+h-1), fill=0)
        x,y,w,h = candidate["context"]
        patch = Image.open(out / "color.png").convert("RGBA")
        patch.putalpha(alpha.crop((x,y,x+w,y+h)))
        if candidate.get("batch_group_id") and candidate.get("composite_policy") != "coherent-auto-v1":
            sx,sy,sw,sh = bbox
            patch = patch.crop((sx-x,sy-y,sx-x+sw,sy-y+sh))
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp")
        patch.save(temporary, format="PNG");temporary.replace(target)
    return {"url": jobs.url(target), "context": bbox if candidate.get("batch_group_id") and candidate.get("composite_policy") != "coherent-auto-v1" else candidate["context"], "candidate_id": cid}


@router.put("/documents/{identifier}/local/layers")
def update_layers(identifier: str, payload: LayersRequest):
    with jobs.LOCK:
        state = local.read_state(identifier)
        local.check_revision(state, payload.expected_revision)
        settings = {}
        for order, item in enumerate(payload.layers):
            if item.slot_id in settings:
                raise HTTPException(400, "图层ID重复")
            slot = local.slot_for(identifier, item.slot_id)
            if item.mask_id and not mask_path(identifier, item.mask_id).is_file():
                raise HTTPException(400, "图层蒙版不存在")
            settings[item.slot_id] = {**item.model_dump(exclude={"slot_id"}), "order": order, "bbox": list(slot.bbox)}
        return local.commit_active(identifier, state, state["active"], layers=settings, force=not state.get("layered"))


@router.post("/documents/{identifier}/local/layers/apply")
def apply_many(identifier: str, payload: ApplyMany):
    with jobs.LOCK:
        state = local.read_state(identifier)
        local.check_revision(state, payload.expected_revision)
        active = dict(state["active"])
        candidates = []
        for cid in payload.candidate_ids:
            item = local.status_at(local.asset(identifier, "candidates", cid))
            if item["status"] != "succeeded":
                raise HTTPException(409, "候选尚未完成或未通过检查")
            local.validate_snapshot(identifier, item, state)
            active[item["slot_id"]] = cid
            candidates.append(item)
        return local.commit_active(identifier, state, active, layers=activation_layers(state, candidates), force=not state.get("layered"))


@router.post("/documents/{identifier}/local/layers/{sid}/delete")
def delete_layer(identifier: str, sid: str, payload: DeleteLayer):
    with jobs.LOCK:
        state = local.read_state(identifier)
        local.check_revision(state, payload.expected_revision)
        document = jobs.get_document(identifier)
        if document.version != payload.expected_document_version:
            raise HTTPException(409, "标定文档已被修改，请刷新后再删除")
        slot = local.slot_for(identifier, sid)
        updated = document.model_copy(deep=True)
        updated.slots = [item for item in updated.slots if item.slot_id != sid]
        updated.reference_bindings.pop(sid, None)
        working = copy.deepcopy(state)
        working.setdefault("removed_slots", {})[sid] = {"slot": slot.model_dump(mode="json"),
            "index": document.slots.index(slot), "binding": document.reference_bindings.get(sid)}
        active = {key: value for key, value in state["active"].items() if key != sid}
        settings = {key: value for key, value in state.get("layers", {}).items() if key != sid}
        return local.commit_document_change(identifier, state, updated, working, active, layers=settings)


def read_image(image):
    raw = image.file.read(40*1024*1024+1)
    if len(raw) > 40*1024*1024:
        raise HTTPException(400, "图片不能超过40MB")
    try:
        result = Image.open(io.BytesIO(raw))
        if max(result.size) > 8192 or min(result.size) < 1:
            raise ValueError()
        return ImageOps.exif_transpose(result).convert("RGBA")
    except (ValueError, OSError, Image.DecompressionBombError) as error:
        raise HTTPException(400, "图片无效或超过8192px") from error


@router.post("/documents/{identifier}/local/layers/{sid}/mask")
def upload_mask(identifier: str, sid: str, image: UploadFile = File(...), expected_revision: int = Form(...)):
    picture = read_image(image)
    with jobs.LOCK:
        state = local.read_state(identifier)
        local.check_revision(state, expected_revision)
        slot = local.slot_for(identifier, sid)
        source = Image.open(local.source_path(identifier))
        x,y,w,h = slot.bbox
        if picture.size not in (source.size, (w,h)):
            raise HTTPException(400, "蒙版须为原图尺寸或当前标定尺寸，不能自动拉伸")
        mask = ImageChops.multiply(picture.convert("L"), picture.getchannel("A"))
        if mask.size != source.size:
            full = Image.new("L", source.size, 0)
            full.paste(mask, (x,y));mask = full
        mid = uuid.uuid4().hex[:12]
        path = mask_path(identifier, mid);path.parent.mkdir(parents=True, exist_ok=True);mask.save(path)
        settings = copy.deepcopy(state.get("layers", {}))
        settings[sid] = {**settings.get(sid, {}), "mask_id": mid, "mask_kind": "painted", "bbox": list(slot.bbox)}
        return local.commit_active(identifier, state, state["active"], layers=settings)


@router.post("/documents/{identifier}/local/layers/{sid}/import")
def import_result(identifier: str, sid: str, image: UploadFile = File(...), expected_revision: int = Form(...), auto_apply: bool = Form(False)):
    picture = read_image(image)
    with jobs.LOCK:
        state = local.read_state(identifier);local.check_revision(state, expected_revision)
        document = jobs.get_document(identifier);slot = local.slot_for(identifier, sid)
        x,y,w,h = slot.bbox
        if picture.size == (document.width, document.height):
            picture = picture.crop((x,y,x+w,y+h))
        elif picture.size != (w,h):
            raise HTTPException(400, "结果须为原图尺寸或当前标定尺寸，不能自动拉伸")
        alpha = Image.new("L", (document.width, document.height), 0)
        alpha.paste(picture.getchannel("A"), (x,y))
        alpha = ImageChops.multiply(alpha, region_mask(document, [slot]))
        candidate = create_candidate(identifier, sid, picture.convert("RGB"), alpha, [x,y,w,h], state, manual=True)
        if auto_apply:
            item = local.status_at(local.asset(identifier, "candidates", candidate))
            local.commit_active(identifier, state, {**state["active"], sid: candidate}, layers=activation_layers(state, [item]))
            state = local.read_state(identifier)
        return local.public_job(identifier, "candidates", candidate, state)


def create_candidate(identifier, sid, color, alpha, context, state, **extra):
    cid = uuid.uuid4().hex[:12];out = local.asset(identifier, "candidates", cid);out.mkdir(parents=True)
    color.save(out / "color.png");alpha.save(out / "alpha.png");alpha.save(out / "mask.png")
    source = Image.open(local.source_path(identifier)).convert("RGB")
    x,y,w,h = context;layer = source.copy();layer.paste(color, (x,y))
    Image.composite(layer, source, alpha).save(out / "preview.png")
    slot = local.slot_for(identifier, sid)
    sx,sy,sw,sh = slot.bbox
    color.crop((sx-x,sy-y,sx-x+sw,sy-y+sh)).resize((72,80)).save(out / "thumbnail.png")
    item = {"id": cid, "slot_id": sid, "bbox": list(slot.bbox), "source_id": state["source_id"], "slot_signature": local.signature(slot),
            "batch_snapshot": {"signature": local.signature(slot), "draft_revision": state["drafts"].get(sid, {}).get("revision", 0)},
            "draft": {"prompt": "导入图层结果", "source_mode": "original", "feather": 0}, "target": "region",
            "status": "succeeded", "created_at": time.time(), "context": context, **extra}
    write_json(out / "status.json", item)
    return cid


def ingest_job(out, job):
    """成功组转换成每标定一个候选，不自动应用；重试不会重复导入成功组。"""
    identifier = job["document_id"]
    submission = jobs.read(out / "submission.json")
    frozen = EditDocument.model_validate(submission["document"])
    state = local.read_state(identifier)
    generated = []
    for group in job["groups"]:
        if group["status"] != "succeeded" or group.get("layer_candidates"):
            continue
        candidate = Image.open(out / group["group_id"] / "candidate.png").convert("RGB")
        gx,gy,_,_ = group["context"]
        allowed = Image.open(out / group["group_id"] / "allowed.png").convert("L")
        group["layer_candidates"] = []
        for sid in group["slot_ids"]:
            slot = next(s for s in frozen.slots if s.slot_id == sid)
            x,y,w,h = slot.bbox
            own_mask = out / group["group_id"] / f"{sid}-mask.png"
            mask = Image.open(own_mask).convert("L") if own_mask.is_file() else ImageChops.multiply(allowed, region_mask(frozen, [slot]))
            own_alpha = out / group["group_id"] / f"{sid}-alpha.png"
            alpha = Image.open(own_alpha).convert("L") if own_alpha.is_file() else mask
            color = candidate
            # 被删除的槽位只保留原任务候选，不往已变化文档写入补丁。
            if not any(s.slot_id == sid for s in jobs.get_document(identifier).slots):
                continue
            cid = create_candidate(identifier, sid, color, alpha, group["context"], state,
                batch_group_id=group["group_id"],
                composite_policy=group.get("composite_policy"),
                alignment=group.get("alignment"), alignment_warning=group.get("alignment_warning", ""),
                content_warning=group.get("content_warning", ""), alignment_policy="display-generated-v1",
                auto_apply=job.get("auto_apply", False), activation_anchor=job.get("activation_anchors", {}).get(sid),
                batch_snapshot=job["slot_snapshots"][sid], slot_signature=job["slot_snapshots"][sid]["signature"],
                batch_job_id=job["job_id"], draft={"prompt": submission.get("local_drafts", {}).get(sid, {}).get("prompt", ""), "source_mode": "original", "feather": 0})
            group["layer_candidates"].append(cid)
            mask.save(local.asset(identifier, "candidates", cid) / "mask.png")
            generated.append(cid)
    if generated and job.get("auto_apply"):
        local.activate_generated(identifier, generated, job["job_id"])
        for group in job["groups"]:
            if any(cid in generated for cid in group.get("layer_candidates", [])):
                results = [local.status_at(local.asset(identifier, "candidates", cid)) for cid in group["layer_candidates"]]
                group["auto_displayed"] = sum(item.get("activation_state") == "displayed" for item in results)
                group["auto_retained"] = len(results) - group["auto_displayed"]
