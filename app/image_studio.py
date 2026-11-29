"""共用 H3 ComfyUI、GPU 锁和首帧素材的图片创作节点。"""

from __future__ import annotations

import asyncio
import base64
import copy
import io
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field, model_validator
from websockets.exceptions import ConnectionClosed, WebSocketException

from .comfy_client import ComfyError
from .config import OUTPUT_DIR, ROOT_DIR, WEB_DIR
from .gpu_scheduler import image_gpu_slot, mark_image_models, release_video_models
from .image_local_edit import LocalCompositeRequest, LocalEditRequest, composite_layers, generate_regions, prepare_regions
from .image_processing import apply_mask, pack_references, validate_mask
from .image_prompt_optimizer import available as image_optimizer_available
from .image_prompt_optimizer import optimize_image_prompt
from .qwen_keys import QwenKeys, QwenPrincipal, assert_visible
from .external_models import apply_models, load_settings as load_external_settings
from .krea_workflow import comfy_prompt as krea_prompt
from .qwen_workflow import (
    MODEL,
    comfy_prompt,
    decode_reference,
    generation_size,
    parse_size,
    png_bytes,
    prepare_native_references,
    steps_for_quality,
    validate_model,
)

logger = logging.getLogger(__name__)


class ImageJobCanceled(Exception):
    """执行器已观察到用户的取消请求。"""


def model_family(model):
    if str(model).lower() in {'minimax-image', 'minimax-h3-image', 'minimaximg'}:
        return 'minimax-image'
    if str(model).lower() == 'moss':
        return 'moss'
    if str(model).lower() == 'qwen21':
        return 'qwen21'
    if str(model).lower() == 'zimage':
        return 'zimage'
    if str(model).lower() in {'krea2', 'krea-2', 'krea-2-turbo', 'krea2-turbo'}:
        return 'krea2'
    validate_model(model)
    return 'qwen21'


def image_graph(family, *args, settings=None, **kwargs):
    if family == 'minimax-image':
        from .minimax_image_workflow import comfy_prompt as build
        return apply_models(build(*args, **kwargs), family, ROOT_DIR, settings=settings)
    if family == 'moss':
        from .moss_workflow import build
        return build(ROOT_DIR, settings, *args)
    if settings and settings.get('recipe'):
        from .workflow_recipes import build
        return build(ROOT_DIR, settings, *args)
    from .zimage_workflow import comfy_prompt as zimage_prompt
    graph = ({'krea2': krea_prompt, 'zimage': zimage_prompt}.get(family, comfy_prompt))(*args, **kwargs)
    return apply_models(graph, family, ROOT_DIR, settings=settings)


class ImageRequest(BaseModel):
    @model_validator(mode='before')
    @classmethod
    def unpack_extra_body(cls, value):
        if isinstance(value, dict) and isinstance(value.get('extra_body'), dict):
            value = dict(value)
            for key in ('workflow_id', 'steps', 'seed', 'cfg', 'sampler_name', 'scheduler', 'denoise', 'advanced', 'n'):
                if key not in value and key in value['extra_body']:
                    value[key] = value['extra_body'][key]
        return value

    workflow_id: str | None = None
    prompt: str = Field(min_length=1, max_length=12000)
    model: str = MODEL
    size: str = "1024x1024"
    quality: str = "auto"
    steps: int | None = Field(default=None, ge=1, le=80)
    seed: int | None = Field(default=None, ge=0, lt=2**63)
    n: int = Field(default=1, ge=1, le=8)
    image: list[str] | str | None = None
    response_format: str = "url"
    transparent: bool = False
    optimize_prompt: bool = False
    mask: str | None = None
    extra_body: dict = Field(default_factory=dict)
    cfg: float | None = Field(default=None, ge=0, le=30, allow_inf_nan=False)
    sampler_name: str | None = None
    scheduler: str | None = None
    denoise: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    advanced: dict = Field(default_factory=dict)


class ImageStudio:
    def __init__(self, comfy, directory: Path | None = None):
        self.comfy = comfy
        from .minimax_image_runtime import Preparation
        self.minimax_preparation = Preparation(ROOT_DIR)
        self.directory = directory or Path(
            os.environ.get("MINIMAX_IMAGE_STUDIO_DIR", OUTPUT_DIR / "image-studio")
        )
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db_path = self.directory / "jobs.sqlite3"
        # 浅复制的独立工作流会话共享这些控制对象。
        self._control = threading.RLock()
        self._canceled = set()
        self._futures = {}
        self._executions = {}
        self.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="image-studio"
        )
        with closing(self.db()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, data TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS images(id TEXT PRIMARY KEY, data TEXT NOT NULL)"
            )
            for row in db.execute("SELECT id, data FROM jobs").fetchall():
                job = json.loads(row[1])
                if job["status"] in {"queued", "running"}:
                    job.update(
                        status="failed",
                        error="服务已重启，未完成任务已停止，请重新提交",
                        finished_at=time.time(),
                    )
                    db.execute(
                        "UPDATE jobs SET data=? WHERE id=?",
                        (json.dumps(job, ensure_ascii=False), row[0]),
                    )
            db.commit()

        self.keys = QwenKeys(self.db_path)
        self._provider_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='image-api')

    def db(self):
        return sqlite3.connect(self.db_path, timeout=30)

    def save(self, table, item):
        assert table in {"jobs", "images"}
        with self._control, closing(self.db()) as db:
            self.check_canceled(item if table == 'jobs' else {'id': item.get('job_id')})
            if table == 'jobs':
                # 生成线程可能还持有删除前的图片快照，不允许重新放回任务详情。
                ids = {row[0] for row in db.execute('SELECT id FROM images')}
                item['images'] = [image for image in item.get('images', []) if image['id'] in ids]
            db.execute(
                f"INSERT OR REPLACE INTO {table}(id,data) VALUES(?,?)",
                (item["id"], json.dumps(item, ensure_ascii=False)),
            )
            db.commit()

    def check_canceled(self, job):
        if job['id'] in self._canceled:
            raise ImageJobCanceled()

    def cancel(self, job_id):
        retry = None
        with self._control:
            job = self.get('jobs', job_id)
            if job['status'] not in {'queued', 'running'}:
                return job
            self._canceled.add(job_id)
            job.update(cancel_requested=True, message='正在停止图片生成，请稍候')
            future = self._futures.get(job_id)
            if (future and future.cancel()) or (not future and job_id not in self._executions):
                job.update(status='canceled', phase='canceled', message='图片生成已取消', finished_at=time.time())
                self._futures.pop(job_id, None)
            elif not future:
                retry = self._executions[job_id]
            # 控制状态绕过执行器 save，避免被自身取消检查拦截。
            self._save_control(job)
        if retry:
            try:
                self.stop_prompt(*retry)
            except Exception as exc:
                raise HTTPException(503, f'停止未确认：{exc}') from exc
            with self._control:
                job = self.get('jobs', job_id)
                job.update(status='canceled', phase='canceled', message='图片生成已取消', error=None, finished_at=time.time())
                self._save_control(job)
                self._executions.pop(job_id, None)
        return job

    @staticmethod
    def stop_prompt(client, prompt_id):
        client.cancel_prompt(prompt_id)
        deadline = time.monotonic() + 20
        while True:
            queue = client._get_json('/queue', timeout=5)
            if not any(row[1] == prompt_id for key in ('queue_running', 'queue_pending') for row in queue.get(key, [])):
                return
            if time.monotonic() >= deadline:
                raise RuntimeError('后端尚未停止该图片任务')
            time.sleep(0.1)

    def _save_control(self, job):
        with closing(self.db()) as db:
            db.execute('UPDATE jobs SET data=? WHERE id=?', (json.dumps(job, ensure_ascii=False), job['id']))
            db.commit()

    def delete_job(self, job_id):
        with self._control:
            job = self.get('jobs', job_id)
            if job['status'] in {'queued', 'running'}:
                raise HTTPException(409, '请先取消生成，确认停止后再删除任务')
            # 只移除任务记录；已经生成的作品和继续编辑所需参考信息保留。
            job['abnormal_cleared'] = True
            self._save_control(job)

    def get(self, table, item_id):
        assert table in {"jobs", "images"}
        with closing(self.db()) as db:
            row = db.execute(
                f"SELECT data FROM {table} WHERE id=?", (item_id,)
            ).fetchone()
        if not row:
            raise HTTPException(404, "图片或任务不存在")
        return json.loads(row[0])

    def list(self, table, limit=100, *, key_id=None):
        assert table in {"jobs", "images"}
        with closing(self.db()) as db:
            where = " WHERE json_extract(data,'$.key_id')=?" if key_id is not None else ''
            where += (' AND ' if where else ' WHERE ') + "COALESCE(json_extract(data,'$.atlas_internal'),0)=0"
            if table == 'jobs':
                where += (' AND ' if where else ' WHERE ') + "COALESCE(json_extract(data,'$.abnormal_cleared'),0)=0"
                # 在 LIMIT 前排除已删空的完成任务，旧记录也不能挤占最近任务名额。
                where += " AND (COALESCE(json_extract(data,'$.status'),'')<>'completed' OR id IN (SELECT json_extract(data,'$.job_id') FROM images))"
            params = (key_id, limit) if key_id is not None else (limit,)
            items = [
                json.loads(row[0])
                for row in db.execute(
                    f"SELECT data FROM {table}{where} ORDER BY json_extract(data,'$.created_at') DESC,rowid DESC LIMIT ?", params
                )
            ]
            if table == "jobs":
                image_ids = {row[0] for row in db.execute("SELECT id FROM images")}
                for job in items:
                    job["images"] = [image for image in job.get("images", []) if image["id"] in image_ids]
            return items

    def clear_abnormal_jobs(self, *, key_id=None):
        removed = []
        with closing(self.db()) as db:
            db.execute('BEGIN IMMEDIATE')
            valid_jobs = set()
            for row in db.execute('SELECT id, data FROM images'):
                image_id, data = row
                if (len(image_id) == 32 and all(char in '0123456789abcdef' for char in image_id)
                        and (self.directory / f'{image_id}.png').is_file()):
                    valid_jobs.add(json.loads(data).get('job_id'))
            for job_id, data in db.execute('SELECT id, data FROM jobs').fetchall():
                job = json.loads(data)
                if job.get('abnormal_cleared') or (key_id is not None and job.get('key_id') != key_id):
                    continue
                status = job.get('status')
                if status not in {'failed', 'error', 'canceled', 'cancelled'} and not (
                    status == 'completed' and job_id not in valid_jobs
                ):
                    continue
                # 保留原任务元数据及参考图，部分成功的图片仍可继续编辑。
                job['abnormal_cleared'] = True
                db.execute('UPDATE jobs SET data=? WHERE id=?', (json.dumps(job, ensure_ascii=False), job_id))
                removed.append(job_id)
            db.commit()
        return removed

    def image_path(self, image_id):
        self.get("images", image_id)
        # ID 由本服务生成，不能使用客户端或 ComfyUI 返回的路径读取本机文件。
        if len(image_id) != 32 or any(
            char not in "0123456789abcdef" for char in image_id
        ):
            raise HTTPException(404, "图片不存在")
        path = self.directory / f"{image_id}.png"
        if not path.is_file():
            raise HTTPException(404, "图片文件已丢失")
        return path

    def work_items(self):
        with closing(self.db()) as db:
            images = [json.loads(row[0]) for row in db.execute("SELECT data FROM images")]
        return [
            {**item, "media_type": "image", "filename": f"{item['id']}.png",
             "output": item["url"], "resolution": f"{item['width']}x{item['height']}",
             "mode": "局部编辑" if item.get("local_edit") or item.get('atlas_document_id') else "图片创作", "has_metadata": True}
            for item in images
            if len(item["id"]) == 32 and all(char in "0123456789abcdef" for char in item["id"])
            and not item.get('atlas_internal')
            and (self.directory / f"{item['id']}.png").is_file()
        ]

    def delete_image(self, image_id):
        with self._control:
            self._delete_image(image_id)

    def _delete_image(self, image_id):
        image = self.get("images", image_id)
        # 同样允许清理文件已丢失的历史记录。
        if len(image_id) != 32 or any(char not in "0123456789abcdef" for char in image_id):
            raise HTTPException(404, "图片不存在")
        with closing(self.db()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM images WHERE id=?", (image_id,))
            row = db.execute("SELECT data FROM jobs WHERE id=?", (image.get("job_id"),)).fetchone()
            if row:
                job = json.loads(row[0])
                job["images"] = [item for item in job.get("images", []) if item["id"] != image_id]
                if not job['images'] and job.get('status') not in {'queued', 'running'}:
                    # 只清理列表记录；提示词、参考图等元数据仍供原作品回填。
                    job['abnormal_cleared'] = True
                db.execute("UPDATE jobs SET data=? WHERE id=?", (json.dumps(job, ensure_ascii=False), job["id"]))
            try:
                (self.directory / f"{image_id}.png").unlink(missing_ok=True)
            except PermissionError as exc:
                raise HTTPException(409, "图片被其他程序占用或无删除权限，关闭预览后可重试") from exc
            except OSError as exc:
                raise HTTPException(500, "无法删除图片文件，请检查输出目录后重试") from exc
            db.commit()

    def reference_path(self, job_id, index):
        job = self.get("jobs", job_id)
        if (
            len(job_id) != 32
            or any(char not in "0123456789abcdef" for char in job_id)
            or index < 0
            or index >= len(job.get("references", []))
        ):
            raise HTTPException(404, "参考图不存在")
        path = self.directory / "references" / job_id / f"{index}.png"
        if not path.is_file():
            raise HTTPException(404, "原参考图文件已丢失，请重新添加")
        return path

    def status(self, model=MODEL, *, settings=None):
        if settings and settings.get('moss') and not getattr(self, '_recipe_session', False):
            from .moss_runtime import MossClient
            session = copy.copy(self); session.comfy = MossClient(ROOT_DIR); session._recipe_session = True
            return session.status(model, settings=settings)
        if settings and settings.get('recipe') and not getattr(self, '_recipe_session', False):
            from .workflow_runtime import RecipeClient
            session = copy.copy(self); session.comfy = RecipeClient(ROOT_DIR); session._recipe_session = True
            return session.status(model, settings=settings)
        family = model_family(model)
        try:
            graph = image_graph(family, 'probe', 512, 512, 1, 1, [], settings=settings)
        except (ValueError, OSError) as error:
            return {'ready': False, 'model': family if family in {'krea2', 'moss', 'minimax-image'} else MODEL,
                    'backend_url': self.comfy.base_url, 'message': str(error)}
        required = {node['class_type'] for node in graph.values()}
        try:
            info = self.comfy._get_json("/object_info", timeout=5)
        except (OSError, ValueError, ComfyError):
            return {
                "ready": False,
                "backend_url": self.comfy.base_url,
                "message": "生成后端尚未启动，提交任务时将自动准备共用后端与图片模型",
            }
        missing = sorted(required - info.keys())
        fields = [(node['class_type'], field, value) for node in graph.values()
                  for field, value in node.get('inputs', {}).items()
                  if field in {'unet_name', 'clip_name', 'vae_name', 'lora_name'}]
        for node, field, name in fields:
            available = (
                info.get(node, {})
                .get("input", {})
                .get("required", {})
                .get(field, [[]])[0]
            )
            if name not in available:
                missing.append(name)
        return {
            "ready": not missing,
            "prompt_optimizer_available": image_optimizer_available(),
            "backend_url": self.comfy.base_url,
            "model": family if family in {'krea2', 'moss', 'minimax-image'} else MODEL,
            "missing": missing,
            "message": ("当前 MOSS 工作流已就绪" if family == 'moss' else "图片与视频共用 ComfyUI")
            if not missing
            else "环境依赖由魔塔补齐；外部权重请在外部模型管理中检查。当前缺少：" + "、".join(missing),
        }

    def create_local_edit(self, request: LocalEditRequest, principal: QwenPrincipal):
        with self._control:
            source = self.get("images", request.source_image_id)
            assert_visible(source, principal)
            original = self.image_path(request.source_image_id).read_bytes()
        try:
            with Image.open(io.BytesIO(original)) as image:
                width, height = image.size
        except OSError as error:
            raise HTTPException(422, "原图无法读取，请重新选择图片") from error
        regions = prepare_regions(request.regions, (width, height), request.model)
        prompt = "\n".join(f"{index}. {region.prompt}" for index, region in enumerate(request.regions, 1))
        return self.create(
            ImageRequest(prompt=prompt, size=f"{width}x{height}", model=request.model),
            principal,
            local_edit=(source, original, regions),
        )

    def local_edit_root(self, image, principal):
        root = image["id"]
        seen = set()
        while root not in seen:
            seen.add(root)
            edit = image.get("local_edit") or {}
            parent = edit.get("root_image_id") or edit.get("source_image_id")
            if not parent or parent in seen:
                return root
            try:
                original = self.get("images", parent)
                assert_visible(original, principal)
            except HTTPException:
                return parent
            if edit.get("root_image_id"):
                return parent
            root, image = parent, original
        return root

    def local_edit_versions(self, image_id, principal):
        image = self.get("images", image_id)
        assert_visible(image, principal)
        root = self.local_edit_root(image, principal)
        scope = "WHERE json_extract(data,'$.key_id')=:owner" if principal.role == "api" else ""
        with closing(self.db()) as db:
            rows = db.execute(f"""
                WITH RECURSIVE visible AS (SELECT id,data FROM images {scope}),
                lineage(id) AS (
                    SELECT :root UNION
                    SELECT visible.id FROM visible JOIN lineage
                    ON json_extract(visible.data,'$.local_edit.source_image_id')=lineage.id
                )
                SELECT data FROM visible
                WHERE id IN (SELECT id FROM lineage)
                OR json_extract(data,'$.local_edit.root_image_id')=:root
                ORDER BY json_extract(data,'$.created_at') DESC LIMIT 100
            """, {"root": root, "owner": principal.id})
            versions = [json.loads(row[0]) for row in rows]
        return {"root_image_id": root, "versions": versions}

    def local_edit_composite(self, image_id, request, principal):
        with self._control:
            image = self.get("images", image_id)
            assert_visible(image, principal)
            edit = image.get("local_edit") or {}
            regions = edit.get("regions", [])
            if not regions or any(not region.get("box") for region in regions):
                raise HTTPException(422, "此历史版本没有保存独立图层")
            directory = self.reference_path(image["job_id"], 0).parent
            try:
                raw = composite_layers(directory, regions, request.layers)
            except OSError as error:
                raise HTTPException(409, "图层文件已丢失，无法重新合成") from error
            if not request.save:
                return Response(raw, media_type="image/png", headers={"Cache-Control": "no-store"})
            identifier = uuid.uuid4().hex
            item = {**image, "id": identifier, "url": f"/api/image-studio/images/{identifier}/file",
                    "filename": f"{identifier}.png", "created_at": time.time(),
                    "favorite": False, "elapsed_seconds": 0,
                    "key_id": principal.id if principal.role == "api" else image.get("key_id"),
                    "local_edit": {**edit, "kind": "图层合成", "parent_version_id": image_id,
                                   "layer_order": [layer.model_dump() for layer in request.layers]}}
            path = self.directory / item["filename"]
            temporary = path.with_suffix(".tmp")
            try:
                temporary.write_bytes(raw)
                temporary.replace(path)
                self.save("images", item)
            except Exception:
                path.unlink(missing_ok=True)
                raise
            finally:
                temporary.unlink(missing_ok=True)
            return item

    def create(self, request: ImageRequest, principal: QwenPrincipal | None = None, *, local_edit=None):
        from .workflow_center import Center
        from .image_model_api import resolve_workflow, sampling_settings
        values = request.image or request.extra_body.get("image") or []
        values = [values] if isinstance(values, str) else values
        if (
            not isinstance(values, list)
            or len(values) > 20
            or not all(isinstance(item, str) for item in values)
        ):
            raise HTTPException(422, "支持最多 20 张 data URL 参考图")
        try:
            if local_edit:
                reference_count = 1 + max(len(region[2]) for region in local_edit[2])
                workflow = resolve_workflow(request, ROOT_DIR, reference_count)
            else:
                workflow = resolve_workflow(request, ROOT_DIR, len(values))
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from error
        try:
            family = workflow['family'] if workflow else model_family(request.model)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        from .minimax_image_workflow import REFERENCE_MAX_SHORT_EDGE
        max_short_edge = REFERENCE_MAX_SHORT_EDGE if family == 'minimax-image' else None
        references = [decode_reference(value, max_short_edge=max_short_edge) for value in values]
        if local_edit:
            references = [local_edit[1]]
        try:
            Center(ROOT_DIR).check_family({'qwen21':'Qwen2.1', 'krea2':'Krea2', 'zimage':'ZImage', 'moss':'MOSS','minimax-image':'MiniMaxImage'}[family])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        external_settings = workflow['settings'] if workflow else load_external_settings(ROOT_DIR).get(family, {})
        prompt = request.prompt.strip()
        if not prompt:
            raise HTTPException(422, "请输入图片创作需求")
        from .workflow_wildcards import expand
        raw_prompt = prompt
        try:
            prompt, wildcard_plan = (prompt, None) if local_edit else expand(prompt, request.seed, ROOT_DIR)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        width, height = parse_size(request.size)
        if family == 'moss':
            external_settings['moss_output_size'] = {'width': width, 'height': height}
        optimize = request.extra_body.get('optimize_prompt',request.optimize_prompt)
        if not isinstance(optimize,bool):raise HTTPException(422,'optimize_prompt必须为布尔值')
        if family == 'zimage' or family == 'minimax-image' and local_edit:
            optimize = False
        steps = workflow['steps'] if workflow and request.steps is None else (8 if family == 'krea2' and request.steps is None else steps_for_quality(request.quality, request.steps))
        if family == 'minimax-image':
            steps = 6
            if len(references) > 16 or request.mask:
                raise HTTPException(422, 'MiniMax Image 支持最多16张参考图，暂不接收蒙版')
            for key, expected in {'cfg': 1, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1}.items():
                value = getattr(request, key, None)
                override = request.advanced.get('main', {}).get(key, request.extra_body.get(key, value))
                if override is not None and override != expected:
                    raise HTTPException(422, f'MiniMax Image 的 {key} 固定为 {expected}')
            if request.steps not in (None, 6):
                raise HTTPException(422, 'MiniMax Image 固定6步采样')
        try:
            if external_settings.get('recipe') and steps < 4:
                raise ValueError('多阶段工作流的采样步数须不少于 4')
            external_settings = sampling_settings(request, workflow, external_settings, steps)
        except (ValueError, TypeError) as error:
            raise HTTPException(422, str(error)) from error
        if workflow:
            workflow['steps'] = external_settings['workflow_steps'] = steps
        if request.seed is not None and request.seed + request.n > 2**63:
            raise HTTPException(422, "seed 与批量数量组合超出 64 位种子范围")
        if external_settings.get('recipe'):
            if local_edit:
                raise HTTPException(422, '所选多阶段工作流暂不支持局部编辑')
            from .workflow_recipes import specification
            spec = specification(external_settings['recipe'])
            if not spec['min_references'] <= len(references) <= spec['max_references']:
                raise HTTPException(422, f'此工作流支持 {spec["min_references"]}～{spec["max_references"]} 张参考图')
            if request.mask:
                raise HTTPException(422, '此多阶段预设不接收蒙版，蒙版编辑请使用 Qwen2.1')
        if family == 'krea2':
            if len(references) > 3:
                raise HTTPException(422, 'Krea2 支持最多 3 张风格参考图')
            if request.mask:
                raise HTTPException(422, 'Krea2 当前支持文生图和风格参考，蒙版编辑请使用 Qwen2.1')
        if family == 'moss' and (references or request.mask):
            raise HTTPException(422, '此 MOSS 工作流只接收文本需求，请移除参考图或蒙版')
        if not external_settings.get('pending_workflow_resources') and (family == 'krea2' or external_settings.get('path') or external_settings.get('components') or external_settings.get('loras')):
            try:
                image_graph(family, 'probe', 512, 512, steps, 1, ['probe.png'] * len(references), settings=external_settings)
            except (ValueError, OSError) as error:
                raise HTTPException(422, str(error)) from error
        mask = decode_reference(request.mask) if request.mask else None
        if mask and not references:
            raise HTTPException(422, "蒙版需要至少一张参考图")
        if mask:
            validate_mask(mask)
        job_id = uuid.uuid4().hex
        saved_references = []
        if references:
            reference_dir = self.directory / "references" / job_id
            reference_dir.mkdir(parents=True, exist_ok=True)
            for index, raw in enumerate(references):
                (reference_dir / f"{index}.png").write_bytes(raw)
                saved_references.append({
                    "name": f"参考图 {index + 1}.png",
                    "url": f"/api/image-studio/jobs/{job_id}/references/{index}",
                })
        if mask:
            (self.directory / "references" / job_id / "mask.png").write_bytes(mask)
        job = {
            "id": job_id,
            "status": "queued",
            "phase": "queued",
            "message": "等待共用 GPU 队列",
            "prompt": prompt,
            "model": family if family in {'krea2', 'zimage', 'moss', 'minimax-image'} else 'qwen-image-2.1',
            "requested_model": request.model,
            "workflow": {k: workflow[k] for k in ('id', 'name', 'family', 'steps', 'cfg')} if workflow else None,
            "workflow_settings": copy.deepcopy(external_settings) if workflow else None,
            "loras": [{'name': Path(item['path']).name, 'strength': item['strength']} for item in external_settings.get('loras', [])],
            "raw_prompt": raw_prompt,
            "wildcard_plan": wildcard_plan,
            "optimize_prompt": optimize,
            "prompt_optimizer": {'source':'assistant','status':'pending'} if optimize else {'source':'original','status':'not_requested'},
            "size": f"{width}x{height}",
            "steps": steps,
            "sampling": copy.deepcopy(external_settings.get('advanced', {})),
            "seed": request.seed,
            "total": request.n,
            "completed": 0,
            "images": [],
            "created_at": time.time(),
            "reference_count": len(references),
            "generation_mode": "参考图生成" if references else "文本生成",
            "references": saved_references,
            "atlas_internal": request.extra_body.get('atlas_internal') is True,
            "mask": bool(mask),
            "transparent": bool(request.transparent or request.extra_body.get("transparent")),
            "key_id": principal.id if principal and principal.role == 'api' else None,
            "key_name": principal.name if principal and principal.role == 'api' else None,
        }
        if local_edit:
            source, _, regions = local_edit
            for index, (_, alpha, assets) in enumerate(regions):
                (reference_dir / f"local-mask-{index}.png").write_bytes(alpha)
                for ref_index, reference in enumerate(assets):
                    (reference_dir / f"local-reference-{index}-{ref_index}.png").write_bytes(reference)
            job.update(
                generation_mode="局部编辑",
                local_edit={"source_image_id": source["id"],
                            "root_image_id": self.local_edit_root(source, principal),
                            "regions": [region[0] for region in regions]},
                local_edit_current=0,
                transparent=bool(source.get("transparent")),
            )
        from .local_assistant_residency import release_for_generation as release_assistant
        release_assistant(OUTPUT_DIR)
        with self._control:
            self.save("jobs", job)
            self._futures[job_id] = self.executor.submit(self.run, copy.deepcopy(job), references, external_settings)
        return job

    def create_provider_job(self, profile, request, body, perform):
        job_id = uuid.UUID(request.request_id.removeprefix('prepare-')).hex
        with self._control:
            try:
                return self.get('jobs', job_id)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
            count = body.get('n', 1)
            job = {
                'id': job_id, 'status': 'queued', 'phase': 'queued', 'created_at': time.time(),
                'message': f'等待 {profile.name} 接收任务', 'prompt': body['prompt'], 'model': profile.model,
                'requested_model': profile.model, 'size': str(body.get('size', '')),
                'total': count if type(count) is int and count > 0 else 1, 'completed': 0, 'images': [],
                'steps': body.get('steps'), 'seed': body.get('seed'), 'reference_count': len(request.references),
                'workflow': {'id': profile.id, 'name': profile.name, 'family': 'API'},
                'generation_mode': '参考图生成' if request.references else '文本生成',
            }
            self.save('jobs', job)
            self._futures[job_id] = self._provider_executor.submit(self._run_provider_job, copy.deepcopy(job), perform)
            return job

    def _run_provider_job(self, job, perform):
        def check():
            self.check_canceled(job)

        try:
            job.update(status='running', phase='sampling', message='图片 API 正在生成', started_at=time.time())
            self.save('jobs', job)
            results = perform(check)
            job['total'] = len(results)
            for index, raw in enumerate(results, 1):
                image_id = uuid.uuid4().hex
                with Image.open(io.BytesIO(raw)) as source:
                    image = source.convert('RGBA' if 'A' in source.getbands() else 'RGB')
                item = {
                    'id': image_id, 'job_id': job['id'], 'model': job['model'], 'workflow': job['workflow'],
                    'requested_model': job['model'], 'prompt': job['prompt'], 'generation_prompt': job['prompt'],
                    'width': image.width, 'height': image.height, 'steps': job['steps'], 'seed': job['seed'],
                    'created_at': time.time(), 'elapsed_seconds': time.time()-job['started_at'],
                    'url': f'/api/image-studio/images/{image_id}/file', 'filename': f'{image_id}.png',
                    'batch_index': index, 'favorite': False, 'transparent': image.mode == 'RGBA',
                    'native_resolution': True,
                }
                with self._control:
                    check()
                    image.save(self.directory / item['filename'])
                    self.save('images', item)
                    job['images'].append(item)
                    job['completed'] = index
                    job['size'] = f'{image.width}x{image.height}'
                    self.save('jobs', job)
            job.update(status='completed', phase='completed', message='图片已保存', finished_at=time.time())
            self.save('jobs', job)
        except Exception as error:
            with self._control:
                if job['id'] in self._canceled:
                    saved = self.get('jobs', job['id'])
                    saved.update(status='canceled', phase='canceled', message='图片生成已取消', finished_at=time.time())
                    self._save_control(saved)
                else:
                    job.update(status='failed', phase='failed', message='图片 API 生成失败', error=str(error), finished_at=time.time())
                    self.save('jobs', job)
        finally:
            with self._control:
                self._futures.pop(job['id'], None)

    def run(self, job, references, external_settings=None):
        try:
            self.check_canceled(job)
            if external_settings and external_settings.get('pending_workflow_resources'):
                from .workflow_preparation import prepare_workflow_resources

                def resource_progress(percent, message):
                    self.check_canceled(job)
                    job.update(status='running', phase='dependencies', message=message, dependency_progress=percent)
                    self.save('jobs', job)

                resource_progress(0, '正在自动补齐所选图片工作流的模型与运行环境')
                prepare_workflow_resources(ROOT_DIR, external_settings['pending_workflow_resources'],
                                           resource_progress, lambda: job['id'] in self._canceled)
                self.check_canceled(job)
                external_settings = copy.deepcopy(external_settings)
                external_settings.pop('pending_workflow_resources')
            if external_settings and external_settings.get('moss') and not getattr(self, '_recipe_session', False):
                from .moss_runtime import MossClient
                session = copy.copy(self); session.comfy = MossClient(ROOT_DIR)
                session._recipe_session = True; session._primary_comfy = self.comfy
                return session.run(job, references, external_settings)
            if external_settings and external_settings.get('recipe') and not getattr(self, '_recipe_session', False):
                from .workflow_runtime import RecipeClient
                session = copy.copy(self)
                session.comfy = RecipeClient(ROOT_DIR)
                session._recipe_session = True
                session._primary_comfy = self.comfy
                return session.run(job, references, external_settings)
            family = model_family(job.get('model', MODEL))
            external_settings = external_settings if external_settings is not None else load_external_settings(ROOT_DIR).get(family, {})
            job.update(phase="prompt", message="正在准备提示词")
            self.save("jobs", job)
            job["prompt"] = job["prompt"].strip()
            if job.get('optimize_prompt'):
                profile_name = external_settings.get('prompt_profile', {}).get('name')
                job.update(message=f'AI助手正在按 {profile_name} 优化需求' if profile_name else
                           'AI助手正在按 MiniMax Image 官方模板优化需求' if family == 'minimax-image' else
                           'AI助手正在优化图片需求' if family == 'krea2' else 'AI助手正在按Qwen-Image 2.1官方规范优化需求')
                self.save('jobs',job)
                width,height=parse_size(job['size'])
                if family == 'moss' and external_settings.get('recipe') == 'moss-hd':
                    width, height = generation_size(width, height, max_pixels=1024*1024, max_edge=1536)
                mask=(self.directory/'references'/job['id']/'mask.png').read_bytes() if job.get('mask') else None
                optimized=optimize_image_prompt(job['prompt'] if job.get('wildcard_plan') else job.get('raw_prompt',job['prompt']),references,width=width,height=height,
                                                transparent=job.get('transparent',False),mask=mask,
                                                **({'workflow_id': external_settings['workflow_id']} if external_settings.get('prompt_profile') else {}),
                                                **({'workflow_profile': external_settings['prompt_profile']} if external_settings.get('prompt_profile') else {}),
                                                **({'model_family': family} if family in {'krea2', 'moss', 'minimax-image'} else {}))
                job.update(optimized_prompt=optimized['prompt'] if optimized['optimizer']['source']=='assistant' else None,
                           prompt_optimizer=optimized['optimizer'],
                           prompt_reference_map=optimized['reference_map'])
                self.save('jobs',job)
            # 模型下载不持有 GPU 锁，H3 视频仍可运行；只在正式托管的本机后端补齐。
            def emit(percent, message):
                job.update(phase="dependencies", message=message, dependency_progress=percent)
                self.save("jobs", job)
            prepare = getattr(self.comfy, "prepare_image_models", None)
            if family == 'minimax-image':
                from .minimax_image_runtime import prepare_models
                prepare_models(ROOT_DIR, emit)
            if family == 'moss':
                self.comfy.prepare_runtime(emit)
            if prepare and family == 'qwen21' and not (external_settings.get('path') or external_settings.get('components')):
                prepare(emit)
            local_edit = job.get("local_edit")
            if job.get("transparent") and not local_edit:
                from .image_background import prepare_model
                prepare_model(emit)
            job.update(phase="queued", message="等待共用 GPU 队列")
            self.save("jobs", job)
            def waiting_for_video():
                job.update(phase="queued", message="等待视频任务完成后继续图片生成")
                self.save("jobs", job)

            with self.gpu_slot(waiting_for_video, lambda: self.check_canceled(job)):
                self.check_canceled(job)
                if not getattr(self, '_recipe_session', False):
                    release_video_models(OUTPUT_DIR, self.comfy)
                prepare_backend = getattr(self.comfy, "prepare_image_backend", None)
                if prepare_backend and family != 'minimax-image':
                    prepare_backend(emit)
                # 预先登记文件名，路径桥在同一 GPU 队列内准备，不影响已有任务。
                image_graph(family, 'probe', 512, 512, 1, 1, [], settings=external_settings)
                if external_settings.get('path') or external_settings.get('components') or external_settings.get('loras'):
                    self.comfy.prepare_external_backend()
                if family == 'minimax-image':
                    self.comfy.prepare_minimax_image_backend()
                self.comfy.ensure_running()
                state = self.status(job.get('model', MODEL), settings=external_settings)
                if not state["ready"]:
                    raise RuntimeError(state["message"])
                mark_image_models(OUTPUT_DIR)
                job.update(
                    status="running",
                    phase="preparing",
                    message="正在准备图片模型与参考图",
                    started_at=time.time(),
                )
                self.save("jobs", job)
                width, height = parse_size(job["size"])
                mask = (self.directory / "references" / job["id"] / "mask.png").read_bytes() if job.get("mask") else None
                sample_w, sample_h = generation_size(width, height, max_pixels=1024 * 1024, max_edge=1536) if mask else generation_size(width, height)
                if family == 'minimax-image':
                    from .minimax_image_workflow import generation_size as minimax_size
                    sample_w, sample_h = minimax_size(width, height)
                if family == 'moss':
                    if external_settings.get('recipe') == 'moss-hd':
                        sample_w, sample_h = generation_size(width, height, max_pixels=1024*1024, max_edge=1536)
                    elif width * height > 4 * 1024 * 1024:
                        raise ValueError('MOSS 当前支持最多 4M 像素，请降低画布尺寸')
                    else:
                        sample_w, sample_h = width, height
                prepared, packed = pack_references([] if local_edit else references, 15 if mask else 16)
                aligned = False
                if not mask and not local_edit and family == 'qwen21':
                    prepared, aligned = prepare_native_references(prepared, sample_w, sample_h)
                prompt = job.get('optimized_prompt') or job["prompt"]
                if packed:
                    prompt += "\nThe last reference is a contact sheet of additional numbered reference images."
                if aligned:
                    prompt = (
                        "在完整目标画布内编辑，首参考四周延展仅用于画幅对齐；用连续场景铺满，不保留空白边框。\n"
                        + prompt
                    )
                names = [self.upload(raw) for raw in prepared]
                if mask:
                    names.append(self.upload(mask))
                    prompt += "\nUse the final reference as an edit mask: white regions may change; preserve everything outside them."
                job['generation_prompt']=prompt
                self.save('jobs',job)
                seed = (
                    job["seed"] if job["seed"] is not None else secrets.randbelow(2**53)
                )
                for index in range(job["total"]):
                    self.check_canceled(job)
                    image_started_at = time.time()
                    if local_edit:
                        def generate_region(region_index, description, size, inputs):
                            self.check_canceled(job)
                            job.update(local_edit_current=region_index + 1, phase="preparing",
                                       message=f"正在准备修改点 {region_index + 1}", sample_step=None, sample_total=None)
                            self.save("jobs", job)
                            graph = image_graph(family, description, *size, job["steps"], seed + region_index,
                                                [self.upload(raw) for raw in inputs], native_references=False,
                                                settings=external_settings)
                            return self.execute(graph, job)

                        raw, prompt = generate_regions(references[0], self.directory / "references" / job["id"],
                                                       local_edit["regions"], family, generate_region)
                        job["generation_prompt"] = prompt
                    else:
                        graph = image_graph(
                            family, prompt, sample_w, sample_h, job["steps"], seed + index, names,
                            native_references=not bool(mask), settings=external_settings
                        )
                        raw = self.execute(graph, job)
                    self.check_canceled(job)
                    if mask:
                        raw = apply_mask(references[0], raw, mask, width, height)
                    image_id = uuid.uuid4().hex
                    with Image.open(io.BytesIO(raw)) as source:
                        image = source.copy()
                    if image.size != (width, height):
                        image = image.resize((width, height), Image.Resampling.LANCZOS)
                    if job.get("transparent") and not local_edit:
                        from .image_background import make_transparent
                        job.update(phase='saving', message='正在生成透明背景并保存 PNG')
                        self.save('jobs', job)
                        buffer = io.BytesIO()
                        image.save(buffer, format="PNG")
                        raw = make_transparent(buffer.getvalue())
                        with Image.open(io.BytesIO(raw)) as transparent_image:
                            image = transparent_image.copy()
                    item = {
                        "id": image_id,
                        "job_id": job["id"],
                        "model": job.get('model', 'qwen-image-2.1'),
                        "workflow": job.get('workflow'),
                        "requested_model": job.get('requested_model'),
                        "sampling": job.get('sampling', {}),
                        "loras": job.get('loras', []),
                        "prompt": job["prompt"],
                        "raw_prompt": job.get('raw_prompt',job['prompt']),
                        "optimized_prompt": job.get('optimized_prompt'),
                        "generation_prompt": prompt,
                        "prompt_optimizer": job.get('prompt_optimizer'),
                        "width": width,
                        "height": height,
                        "steps": job["steps"],
                        "elapsed_seconds": max(0, time.time() - image_started_at),
                        "seed": seed + index,
                        "created_at": time.time(),
                        "sampling_size": f"{sample_w}x{sample_h}",
                        "native_resolution": (width, height) == (sample_w, sample_h),
                        "url": f"/api/image-studio/images/{image_id}/file",
                        "prompt_id": job.get("prompt_id"),
                        "backend_url": self.comfy.base_url,
                        "filename": f"{image_id}.png",
                        "favorite": False,
                        "batch_index": index + 1,
                        "transparent": job.get("transparent", False),
                        "masked": job.get("mask", False),
                        "key_id": job.get('key_id'),
                        "key_name": job.get('key_name'),
                    }
                    if local_edit:
                        item.update(local_edit=local_edit, masked=True, sampling_size=None, native_resolution=False)
                    if job.get('atlas_internal'):
                        item['atlas_internal'] = True
                    with self._control:
                        self.check_canceled(job)
                        image.save(self.directory / f"{image_id}.png")
                        self.save("images", item)
                        job["images"].append(item)
                        job["completed"] += 1
                        self.save("jobs", job)
                job.update(
                    status="completed",
                    phase="completed",
                    message="局部修改已完成并保存到作品管理" if local_edit else "图片已完成，可用作视频首帧",
                    finished_at=time.time(),
                )
                self.save("jobs", job)
        except ImageJobCanceled:
            with self._control:
                saved = self.get('jobs', job['id'])
                saved.update(status='canceled', phase='canceled', message='图片生成已取消', finished_at=time.time())
                self._save_control(saved)
        except Exception as exc:
            logger.exception("图片创作任务失败: %s", job["id"])
            job.update(
                status="failed",
                phase="prompt_failed" if job.get('optimize_prompt') and job.get('phase')=='prompt' else "failed",
                error=str(getattr(exc, "detail", exc)),
                message="图片生成失败",
                finished_at=time.time(),
            )
            with self._control:
                if job['id'] in self._canceled:
                    # 后端停止失败必须如实报告，不能伪装成已取消。
                    saved = self.get('jobs', job['id'])
                    if job['id'] in self._executions:
                        saved.update(phase='cancel_failed', message='图片任务停止未确认，请重试取消', status='running', error=str(exc))
                    else:
                        saved.update(status='canceled', phase='canceled', message='图片生成已取消', error=None, finished_at=time.time())
                    self._save_control(saved)
                else:
                    self.save("jobs", job)
        finally:
            with self._control:
                if not getattr(self, '_recipe_session', False):
                    self._futures.pop(job['id'], None)

    @contextmanager
    def gpu_slot(self, waiting, check=lambda: None):
        with image_gpu_slot(OUTPUT_DIR, waiting, check=check):
            if getattr(self, '_recipe_session', False):
                from .gpu_scheduler import release_local_models_for_auxiliary
                release_local_models_for_auxiliary(OUTPUT_DIR, self._primary_comfy)
            try:
                yield
            finally:
                if getattr(self, '_recipe_session', False):
                    try:
                        self.comfy.release_models_for_switch()
                        (OUTPUT_DIR / 'runtime/image-model-resident.json').unlink(missing_ok=True)
                    except Exception:
                        logger.exception('多阶段后端释放缓存失败')

    def upload(self, raw):
        boundary = uuid.uuid4().hex
        body = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="h3_image_{uuid.uuid4().hex}.png"\r\nContent-Type: image/png\r\n\r\n'
            ).encode()
            + raw
            + f"\r\n--{boundary}--\r\n".encode()
        )
        req = urllib.request.Request(
            self.comfy.base_url + "/upload/image",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            req, timeout=90
        ) as response:
            item = json.load(response)
        return "/".join(filter(None, [item.get("subfolder"), item["name"]]))

    def execute(self, graph, job):
        from websockets.sync.client import connect

        client_id = uuid.uuid4().hex
        ws = None
        prompt_id = None
        keep_execution = False
        try:
            self.check_canceled(job)
            try:
                ws = connect(
                    self.comfy.base_url.replace("http", "ws", 1)
                    + "/ws?clientId="
                    + client_id,
                    open_timeout=5,
                    proxy=None,
                    max_size=16 * 1024 * 1024,
                )
            except (OSError, WebSocketException, TimeoutError):
                logger.info("图片事件连接不可用，仅报告队列确认的生成状态")
            self.check_canceled(job)
            result = self.comfy._post_json(
                "/prompt",
                json.dumps({"prompt": graph, "client_id": client_id}).encode(),
            )
            prompt_id = result.get("prompt_id")
            if not prompt_id:
                raise RuntimeError("ComfyUI 未返回图片任务 ID：" + str(result)[:600])
            with self._control:
                self._executions[job['id']] = (self.comfy, prompt_id)
            job.update(
                prompt_id=prompt_id,
                phase="running",
                message="ComfyUI 正在生成图片",
                sample_step=None,
                sample_total=None,
            )
            self.save("jobs", job)
            deadline, next_poll, missing_since = time.monotonic() + 2400, 0, None
            while time.monotonic() < deadline:
                self.check_canceled(job)
                if ws:
                    try:
                        raw = ws.recv(timeout=0.3)
                        event = json.loads(raw) if isinstance(raw, str) else {}
                        data = event.get("data", {})
                        if data.get("prompt_id") == prompt_id:
                            if (
                                event.get("type") == "progress"
                                and data.get("max", 0) > 0
                            ):
                                job.update(
                                    phase="sampling",
                                    sample_step=data["value"],
                                    sample_total=data["max"],
                                    message=f"图片采样 {data['value']}/{data['max']}",
                                )
                                self.save("jobs", job)
                            elif event.get("type") == "executing" and data.get("node"):
                                node = str(data["node"])
                                phase, message = {
                                    "4": ("encoding", "正在理解提示词与参考画面"),
                                    "6": ("sampling", "正在采样图片"),
                                    "7": ("decoding", "正在解码图片"),
                                    "8": ("saving", "正在保存图片"),
                                }.get(node, ("preparing", "正在加载图片模型"))
                                job.update(
                                    phase=phase,
                                    message=message,
                                    sample_step=None,
                                    sample_total=None,
                                )
                                self.save("jobs", job)
                    except TimeoutError:
                        pass
                    except (ConnectionClosed, OSError, ValueError, KeyError, TypeError):
                        ws.close()
                        ws = None
                        job.update(sample_step=None, sample_total=None)
                        self.save("jobs", job)
                else:
                    time.sleep(0.5)
                if time.monotonic() < next_poll:
                    continue
                next_poll = time.monotonic() + 2
                history = self.comfy._get_json(f"/history/{prompt_id}", timeout=20).get(
                    prompt_id
                )
                if history:
                    status = history.get("status", {})
                    if status.get("status_str") != "success":
                        errors = [
                            value.get("exception_message", str(value))
                            for kind, value in status.get("messages", [])
                            if kind == "execution_error"
                        ]
                        raise RuntimeError(
                            "ComfyUI 图片生成失败：" + str(errors or status)[:1200]
                        )
                    images = history.get("outputs", {}).get("8", {}).get("images", [])
                    if not images:
                        raise RuntimeError("ComfyUI 任务完成但没有图片输出")
                    params = urllib.parse.urlencode(
                        {
                            "filename": images[0]["filename"],
                            "subfolder": images[0].get("subfolder", ""),
                            "type": "output",
                        }
                    )
                    with urllib.request.build_opener(
                        urllib.request.ProxyHandler({})
                    ).open(
                        self.comfy.base_url + "/view?" + params, timeout=90
                    ) as response:
                        return response.read()
                queue = self.comfy._get_json("/queue", timeout=10)
                present = any(
                    row[1] == prompt_id
                    for key in ("queue_running", "queue_pending")
                    for row in queue.get(key, [])
                )
                missing_since = None if present else missing_since or time.monotonic()
                if missing_since and time.monotonic() - missing_since > 30:
                    raise RuntimeError("图片任务已从 ComfyUI 队列消失，请重新提交")
            raise TimeoutError("图片生成超过 40 分钟，已请求停止该任务")
        except Exception as exc:
            canceled = isinstance(exc, ImageJobCanceled) or job['id'] in self._canceled
            if prompt_id:
                # 仅取消本任务，不打断其他软件或 H3 的任务。
                try:
                    if canceled:
                        self.stop_prompt(self.comfy, prompt_id)
                    else:
                        self.comfy.cancel_prompt(prompt_id)
                except Exception:
                    logger.exception("无法取消图片任务 %s", prompt_id)
                    if canceled:
                        keep_execution = True
                        raise
            if canceled:
                raise ImageJobCanceled() from exc
            raise
        finally:
            if not keep_execution:
                with self._control:
                    self._executions.pop(job['id'], None)
            if ws:
                ws.close()


def install_routes(app, jobs):
    from .browser_assets import asset_prefix

    static_prefix = asset_prefix(WEB_DIR)
    studio = ImageStudio(jobs._comfy)
    source = ROOT_DIR.parent / 'qwen2.1/data/gallery.sqlite3'
    if not os.environ.get('MINIMAX_IMAGE_STUDIO_DIR') and studio.directory.resolve() == (OUTPUT_DIR / 'image-studio').resolve() and source.is_file():
        from .qwen_key_migration import migrate_legacy
        try:
            migrate_legacy(studio, source)
        except Exception as exc:
            studio.keys.migration_error = str(exc)
            logger.error('旧 Qwen 密钥迁移未完成：%s', exc)
    router = APIRouter()
    from .image_browser_session import ImageBrowserSession
    browser_session = ImageBrowserSession(studio.keys)

    @router.post('/api/image-studio/session')
    def login(request: Request, response: Response):
        return browser_session.login(request, response)

    @router.delete('/api/image-studio/session')
    def logout(request: Request, response: Response):
        return browser_session.logout(request, response)

    @router.get("/image-studio/")
    def page():
        document = (WEB_DIR / "image-studio/index.html").read_text(encoding='utf-8')
        # 独立入口与嵌入页共用完整、带内容版本的模块目录。
        document = document.replace('<head>', f'<head><base href="{static_prefix}/image-studio/">', 1)
        return HTMLResponse(document, headers={'Cache-Control': 'no-store'})

    @router.get('/api/image-studio/workflows')
    def workflows(principal: QwenPrincipal = Depends(browser_session.principal)):
        from .workflow_center import Center
        return Center(ROOT_DIR).choices()

    @router.post('/api/image-studio/minimax-image/prepare')
    def prepare_minimax(principal: QwenPrincipal = Depends(browser_session.principal)):
        from .workflow_center import Center
        Center(ROOT_DIR).check_family('MiniMaxImage')
        return studio.minimax_preparation.start()

    @router.get('/api/image-studio/minimax-image/prepare')
    def minimax_preparation(principal: QwenPrincipal = Depends(browser_session.principal)):
        return studio.minimax_preparation.status()

    @router.get("/api/image-studio/status")
    def status(model: str = MODEL, workflow_id: str = '', principal: QwenPrincipal = Depends(browser_session.principal)):
        from .workflow_center import Center
        try:
            workflow = None if model_family(model) == 'minimax-image' and not workflow_id else Center(ROOT_DIR).resolve(workflow_id, '图片', prepare_missing=True)
            family=workflow['family'] if workflow else model_family(model)
            Center(ROOT_DIR).check_family({'qwen21':'Qwen2.1','krea2':'Krea2','zimage':'ZImage','moss':'MOSS','minimax-image':'MiniMaxImage'}[family])
        except ValueError as error:
            return {'ready': False, 'message': str(error), 'browser_authenticated': principal.role == 'api'}
        if workflow and workflow['settings'].get('pending_workflow_resources'):
            return {'ready': False, 'message': '首次生成时自动下载并校验所选工作流资源',
                    'auto_prepare': True, 'browser_authenticated': principal.role == 'api'}
        return {**studio.status(workflow['family'] if workflow else model, settings=workflow['settings'] if workflow else None),
                'browser_authenticated': principal.role == 'api'}

    @router.post("/api/image-studio/jobs", status_code=202)
    def create(request: ImageRequest, principal: QwenPrincipal = Depends(browser_session.principal)):
        return studio.create(request, principal)

    @router.post("/api/image-studio/local-edits", status_code=202)
    def create_local_edit(request: LocalEditRequest, principal: QwenPrincipal = Depends(browser_session.principal)):
        return studio.create_local_edit(request, principal)

    @router.get("/api/image-studio/jobs")
    def list_jobs(principal: QwenPrincipal = Depends(browser_session.principal)):
        return {"jobs": studio.list('jobs', key_id=principal.id if principal.role == 'api' else None)}

    @router.post('/api/image-studio/jobs/clear-abnormal')
    def clear_abnormal_jobs(principal: QwenPrincipal = Depends(browser_session.principal)):
        removed = studio.clear_abnormal_jobs(key_id=principal.id if principal.role == 'api' else None)
        return {'removed_ids': removed, 'removed_count': len(removed)}

    @router.get("/api/image-studio/jobs/{job_id}")
    def get_job(job_id: str, principal: QwenPrincipal = Depends(browser_session.principal)):
        item = studio.get("jobs", job_id)
        assert_visible(item, principal)
        return item

    @router.get("/api/image-studio/jobs/{job_id}/references/{index}")
    def reference(job_id: str, index: int, principal: QwenPrincipal = Depends(browser_session.principal)):
        assert_visible(studio.get('jobs', job_id), principal)
        return FileResponse(studio.reference_path(job_id, index), media_type="image/png")

    @router.get("/api/image-studio/images")
    def images(principal: QwenPrincipal = Depends(browser_session.principal)):
        return {"images": studio.list('images', key_id=principal.id if principal.role == 'api' else None)}

    @router.get("/api/image-studio/images/{image_id}")
    def image(image_id: str, principal: QwenPrincipal = Depends(browser_session.principal)):
        item = studio.get("images", image_id)
        assert_visible(item, principal)
        return item

    @router.get("/api/image-studio/images/{image_id}/local-edit-versions")
    def local_edit_versions(image_id: str, principal: QwenPrincipal = Depends(browser_session.principal)):
        return studio.local_edit_versions(image_id, principal)

    @router.post("/api/image-studio/images/{image_id}/local-edit-composite")
    def local_edit_composite(image_id: str, request: LocalCompositeRequest,
                             principal: QwenPrincipal = Depends(browser_session.principal)):
        return studio.local_edit_composite(image_id, request, principal)

    @router.post('/api/image-studio/jobs/{job_id}/cancel')
    def cancel_job(job_id: str, principal: QwenPrincipal = Depends(browser_session.principal)):
        assert_visible(studio.get('jobs', job_id), principal)
        return studio.cancel(job_id)

    @router.delete('/api/image-studio/jobs/{job_id}')
    def delete_job(job_id: str, principal: QwenPrincipal = Depends(browser_session.principal)):
        assert_visible(studio.get('jobs', job_id), principal)
        studio.delete_job(job_id)
        return {'deleted': True}

    @router.get("/api/image-studio/images/{image_id}/file")
    def file(image_id: str, principal: QwenPrincipal = Depends(browser_session.principal)):
        assert_visible(studio.get('images', image_id), principal)
        return FileResponse(studio.image_path(image_id), media_type="image/png", headers={"Vary": "Origin"})

    @router.delete("/api/image-studio/images/{image_id}")
    def delete_image(image_id: str, principal: QwenPrincipal = Depends(browser_session.principal)):
        assert_visible(studio.get('images', image_id), principal)
        studio.delete_image(image_id)
        return {"deleted": True}

    @router.get("/v1/models")
    def models(
        principal: QwenPrincipal = Depends(studio.keys.principal),
        model_type: Literal['image', 'video'] | None = Query(default=None, alias='type'),
    ):
        items = [
            {
                "id": MODEL,
                "object": "model",
                "created": 0,
                "owned_by": "local",
                "type": "image",
                "display_name": "Qwen Image 2.1",
                "native_max_pixels": 2048 * 2048,
                "metadata": {"native_max_pixels": 2048 * 2048, "reference_canvas": True,
                             "mask_max_pixels": 1024 * 1024, "kv_cache": "cpu-lossless",
                             "max_request_references": 20, "transparent_background": True,
                             "input_modalities": ["text", "image"], "output_modalities": ["image"],
                             "protocol": "openai_images"},
            },
            {
                "id": "minimax-h3",
                "object": "model",
                "created": 0,
                "owned_by": "local",
                "type": "video",
                "display_name": "MiniMax H3",
                "metadata": {
                    "input_modalities": ["text", "image", "video", "audio"],
                    "output_modalities": ["video", "audio"],
                    "protocol": "minimax_h3",
                    "generation_endpoint": "/api/generate",
                    "upload_endpoint": "/api/generate-upload",
                    "task_endpoint": "/api/jobs/{job_id}",
                    "download_endpoint": "/api/jobs/{job_id}/download",
                    "service": "main",
                },
            },
        ]
        items.insert(1, {'id': 'krea2', 'object': 'model', 'created': 0, 'owned_by': 'local',
                         'type': 'image', 'display_name': 'Krea2 Turbo',
                         'metadata': {'input_modalities': ['text', 'image'], 'output_modalities': ['image'],
                                      'max_request_references': 3, 'external_weights_required': True,
                                      'reference_mode': 'style', 'protocol': 'openai_images'}})
        items.insert(1, {'id': 'minimax-image', 'object': 'model', 'created': 0, 'owned_by': 'local', 'type': 'image', 'display_name': 'MiniMax H3 Image', 'metadata': {'family': 'MiniMaxImage', 'max_request_references': 16, 'protocol': 'openai_images', 'input_modalities': ['text', 'image'], 'output_modalities': ['image']}})
        from .image_model_api import workflow_models
        discovered = workflow_models(ROOT_DIR)
        for item in items:
            if item['type'] != 'image':
                continue
            family = 'MiniMaxImage' if item['id'] == 'minimax-image' else 'Krea2' if item['id'] == 'krea2' else 'Qwen2.1'
            matches = [w for w in discovered if w['metadata']['family'] == family]
            matches.sort(key=lambda w: (not w['metadata']['ready'], not w['metadata']['default']))
            if matches:
                item['metadata'].update(matches[0]['metadata'], alias=True)
        items.extend(discovered)
        return {
            "object": "list",
            "data": [item for item in items if model_type is None or item['type'] == model_type],
        }

    def result_url(request, item):
        prefix = request.scope.get('root_path', '').rstrip('/')
        path = f"{prefix}/api/images/{item['id']}/file" if prefix.endswith('/qwen') or request.scope.get('qwen_legacy') else item['url']
        return str(request.url.replace(path=path, query=''))

    async def openai_result(payload, request):
        response_format = payload.extra_body.get(
            "response_format", payload.response_format
        )
        if response_format not in {"url", "b64_json"}:
            raise HTTPException(422, "response_format 仅支持 url 或 b64_json")
        job = studio.create(payload, studio.keys.principal(request))
        while job["status"] in {"queued", "running"}:
            await asyncio.sleep(0.5)
            job = studio.get("jobs", job["id"])
        if job["status"] != "completed":
            raise HTTPException(502, job.get("error", "图片生成失败"))
        data = []
        for item in job["images"]:
            result = (
                {
                    "b64_json": base64.b64encode(
                        studio.image_path(item["id"]).read_bytes()
                    ).decode()
                }
                if response_format == "b64_json"
                else {"url": result_url(request, item)}
            )
            result.update(
                sampling_size=item["sampling_size"],
                native_resolution=item["native_resolution"],
            )
            if item.get('optimized_prompt'):result['revised_prompt']=item['optimized_prompt']
            data.append(result)
        return {"created": int(job["finished_at"]), "data": data, "job_id": job["id"],
                "model": job.get('requested_model'), "workflow": job.get('workflow'),
                "sampling": job.get('sampling', {}), "steps": job['steps']}

    @router.post("/v1/images/generations")
    async def generate(payload: ImageRequest, request: Request):
        return await openai_result(payload, request)

    @router.post("/v1/images/edits")
    async def edit(
        request: Request,
        prompt: Annotated[str, Form(min_length=1, max_length=12000)],
        image: Annotated[list[UploadFile] | None, File()] = None,
        image_array: Annotated[list[UploadFile] | None, File(alias="image[]")] = None,
        model: str = Form(MODEL),
        size: str = Form("1024x1024"),
        quality: str = Form("auto"),
        n: int = Form(1, ge=1, le=8),
        response_format: str = Form("url"),
        steps: int | None = Form(None, ge=1, le=80),
        seed: int | None = Form(None, ge=0, lt=2**63),
        transparent: bool = Form(False),
        optimize_prompt: bool = Form(False),
        mask: Annotated[UploadFile | None, File()] = None,
        workflow_id: str | None = Form(None),
        cfg: float | None = Form(None, ge=0, le=30),
        sampler_name: str | None = Form(None),
        scheduler: str | None = Form(None),
        denoise: float | None = Form(None, ge=0, le=1),
        advanced: str = Form('{}'),
    ):
        uploads = (image or []) + (image_array or [])
        if not uploads:
            raise HTTPException(422, "请通过 image 或 image[] 上传至少一张参考图")
        if len(uploads) > 20:
            raise HTTPException(422, "参考图最多 20 张")
        references = []
        for upload in uploads:
            raw = await upload.read(24 * 1024 * 1024 + 1)
            references.append(
                # 由 create 解析实际工作流后统一解码，避免在此提前按其他模型限制拒绝大图。
                "data:image/png;base64," + base64.b64encode(raw).decode()
            )
        try:
            advanced_values = json.loads(advanced)
            if not isinstance(advanced_values, dict):
                raise ValueError('advanced 必须为 JSON 对象')
        except (ValueError, TypeError) as error:
            raise HTTPException(422, 'advanced 必须为 JSON 对象') from error
        payload = ImageRequest(
            prompt=prompt,
            model=model,
            size=size,
            quality=quality,
            n=n,
            response_format=response_format,
            image=references,
            steps=steps,
            seed=seed,
            transparent=transparent,
            optimize_prompt=optimize_prompt,
            workflow_id=workflow_id,
            cfg=cfg,
            sampler_name=sampler_name,
            scheduler=scheduler,
            denoise=denoise,
            advanced=advanced_values,
            mask="data:image/png;base64," + base64.b64encode(png_bytes(await mask.read(24 * 1024 * 1024 + 1))).decode() if mask else None,
        )
        return await openai_result(payload, request)

    app.include_router(router)
    # /image-studio/ 的相对 CSS/JS URL 必须由同一路径提供。
    app.mount('/image-studio', StaticFiles(directory=str(WEB_DIR / 'image-studio')), name='image-studio-assets')
    from .qwen_api import install_qwen_api
    install_qwen_api(app, studio, ImageRequest, generate, edit, models)
    from .atlas_workbench import install_routes as install_atlas_routes
    install_atlas_routes(app, studio, browser_session)
    return studio
