from __future__ import annotations

import json
import logging
import traceback
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, fields, replace
from functools import lru_cache
from pathlib import Path
from threading import Lock, RLock
from time import time
from typing import Callable
from urllib.parse import quote, unquote

from .acceleration import validate_acceleration_prompt
from .comfy_client import ComfyClient, ComfyError
from .config import (
    ROOT_DIR,
    WEB_OUTPUT_DIR,
    acceleration_mode,
    free_gpu_cache_after_task,
    nsfw_enabled,
)
from .config import (
    nsfw_profile as configured_nsfw_profile,
)
from .h3_memory import (
    LOW_VRAM_GPU_LIMIT_GB,
    compatible_resolution,
    gpu_memory_total_gb,
    use_reference_streaming,
)
from .h3_workflow import (
    H3Request,
    build_prompt,
    low_vram_depth_chunk_rows,
    memory_chunk_rows,
    resolve_nsfw_profile,
    sanitize_request,
)
from .job_store import JobStore
from .gpu_scheduler import finish_video, mark_video_models, release_image_models, reserve_video, video_gpu_slot
from .library import WorkItem, WorkLibrary, latest_upscaled_outputs
from .upscale_settings import load_upscale_settings
from .video_names import promote_generated_video


@lru_cache(maxsize=4)
def _archived_video_elapsed_times(path: Path, stamp: tuple[int, int]) -> dict[str, float]:
    records = json.loads(path.read_text(encoding='utf-8-sig'))
    return {
        row['filename']: row['elapsed_seconds'] for row in records
        if row.get('kind') == 'video' and row.get('status') == 'done' and not row.get('archivedDeleted')
        and row.get('filename') and row.get('localPath') and row.get('elapsed_seconds') is not None
    }


@dataclass
class Job:
    id: str
    status: str = "queued"
    message: str = "等待开始"
    created_at: float = field(default_factory=time)
    started_at: float | None = None
    updated_at: float = field(default_factory=time)
    output: str | None = None
    upscale: dict | None = None
    error: str | None = None
    completed_at: float | None = None
    elapsed_seconds: float | None = None
    mode: str = "keyframes"
    prompt: str = ""
    user_brief: str = ""
    prompt_plan: dict = field(default_factory=dict)
    resolution: str = ""
    requested_resolution: str = ""
    resolution_adjustment: str = ""
    duration: float = 0
    steps: int = 0
    seed: int | None = None
    first_frame: str | None = None
    last_frame: str | None = None
    reference_images: tuple[str, ...] = ()
    reference_videos: tuple[str, ...] = ()
    reference_audios: tuple[str, ...] = ()
    depth_control: bool = False
    control_video: str | None = None
    control_strength: float = 1.0
    reference_model: str = "ref2va"
    acceleration_mode: str | None = None
    nsfw_enabled: bool | None = None
    nsfw_profile: str | None = None
    progress: int = 0
    sampling_timing: dict | None = None
    external_models: dict = field(default_factory=dict)
    workflow: dict | None = None
    model_preparation: dict | None = None


def _numeric_api_value(value):
    try:
        return max(0, float(value))
    except (TypeError, ValueError):
        return 0


LONG_RUN_SECONDS = 20 * 60


class JobManager:
    def __init__(
        self,
        store: JobStore | None = None,
        library: WorkLibrary | None = None,
        migrate_legacy: bool = True,
        queue_upscale: Callable[[str, dict], Future[Path]] | None = None,
    ) -> None:
        self._jobs: dict[str, Job] = {}
        self._job_order: dict[str, int] = {}
        self._next_order = 0
        self._lock = RLock()
        self._request_lock = Lock()
        self._prompt_ids: dict[str, str] = {}
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._provider_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='video-api')
        self._queue_upscale = queue_upscale
        self._comfy = ComfyClient()
        self._library = library or WorkLibrary()
        self._store = store or JobStore()
        if migrate_legacy:
            self._migrate_legacy_history()
        self._store.fail_incomplete()

    def create(self, data: dict, *, request_id: str | None = None) -> Job:
        if request_id is not None:
            identifier = str(uuid.UUID(request_id))
            with self._request_lock:
                existing = self.get(identifier)
                return existing if existing is not None else self._create(data, identifier)
        return self._create(data)

    def create_provider_job(self, profile, request, body, perform):
        identifier = str(uuid.UUID(request.request_id.removeprefix('prepare-')))
        with self._request_lock:
            existing = self.get(identifier)
            if existing is not None:
                return asdict(existing)
            job = Job(
                id=identifier, mode='keyframes', prompt=body['prompt'], user_brief=body['prompt'],
                resolution=str(body.get('size') or body.get('resolution') or ''),
                duration=_numeric_api_value(body.get('seconds', body.get('duration'))),
                steps=int(_numeric_api_value(body.get('steps'))),
                seed=body.get('seed') if type(body.get('seed')) is int else None,
                message=f'等待 {profile.name} 接收任务',
                workflow={'id': profile.id, 'name': profile.name, 'family': 'API'},
            )
            self._store.save(asdict(job))
            with self._lock:
                self._job_order[job.id] = self._next_order
                self._next_order += 1
                self._jobs[job.id] = job
            self._provider_executor.submit(self._run_provider_job, job, perform)
            return asdict(job)

    def _run_provider_job(self, job, perform):
        from .clone_depth_runtime import check_canceled

        def check():
            check_canceled(lambda: self._is_canceled(job.id))

        started = time()
        temporary = WEB_OUTPUT_DIR / f'.{job.id}.mp4'
        try:
            check()
            self._update(job.id, status='running', started_at=started, message='视频 API 正在生成')
            raw, = perform(check)
            if raw[4:8] != b'ftyp':
                raise ValueError('视频 API 未返回 MP4 文件')
            check()
            temporary.write_bytes(raw)
            output = promote_generated_video(temporary, WEB_OUTPUT_DIR)
            url = f'/outputs/{output.name}'
            completed = time()
            self._library.add(WorkItem(
                id=job.id, output=url, filename=output.name, prompt=job.prompt, resolution=job.resolution,
                duration=job.duration, steps=job.steps, seed=job.seed, mode=job.mode, first_frame=None,
                last_frame=None, reference_images=[], reference_videos=[], reference_audios=[],
                created_at=job.created_at, completed_at=completed, elapsed_seconds=completed-started,
                user_brief=job.user_brief,
            ))
            self._update(job.id, status='done', progress=100, message='视频已保存', output=url,
                         completed_at=completed, elapsed_seconds=completed-started)
        except Exception as error:
            if not self._is_canceled(job.id):
                self._update(job.id, status='error', message='视频 API 生成失败', error=str(error), completed_at=time())
        finally:
            temporary.unlink(missing_ok=True)

    def _create(self, data: dict, request_id: str | None = None) -> Job:
        startup=self._comfy.startup_status()
        # 托管HTTP入口已经封住新提交；已接收的上传/克隆任务仍须完成内部H3入队，
        # 否则“等待任务结束”的重启会反过来使这些准备中的任务失败。
        draining=getattr(self._comfy,'_managed_service',None) and startup.get('state')=='waiting_idle'
        if startup.get('restarting') is True and not draining:
            raise ValueError('正在切换加速方案并重启 ComfyUI，请等待首页显示就绪后再提交新任务')
        from .workflow_center import Center
        from .h3_auto_acceleration import ensure_policy, automatic_default, expected_native_runtime
        capacity = gpu_memory_total_gb()
        policy = ensure_policy(ROOT_DIR, vram_gb=capacity)
        configured_mode = acceleration_mode()
        automatic = not data.get('workflow_id') and policy.get('automatic')
        workflow_id = automatic_default(ROOT_DIR, data.get('mode', 'keyframes'), state=policy) if automatic else data.get('workflow_id')
        if not data.get('workflow_id') and configured_mode == 'vsa_4step':
            workflow_id = '__legacy__'
        resolver = Center(ROOT_DIR)
        workflow = resolver.resolve(workflow_id, '视频', mode=data.get('mode', 'keyframes'), prepare_missing=True)
        if workflow:
            data = {**data, 'steps': workflow['steps'] if data.get('steps') is None else data['steps']}
            if data.get('mode') == 'references':
                data['reference_model'] = 'ref2va' if workflow['settings'].get('workflow_route') == 'REF2VA' else 'fl2va'
        req = sanitize_request(data)
        from .workflow_wildcards import expand
        expanded, wildcard_plan = expand(req.prompt, req.seed, ROOT_DIR)
        if wildcard_plan:
            data = {**data, 'user_brief': data.get('user_brief') or req.prompt,
                    'prompt_plan': {**(data.get('prompt_plan') or {}), 'wildcards': wildcard_plan}}
            req = replace(req, prompt=expanded)
        if workflow:
            from .workflow_recipes import normalize_advanced
            workflow['settings']['advanced'] = normalize_advanced(workflow['settings'].get('advanced', {}),
                family='H3', default_h3=workflow['id'] == 'h3-default', steps=req.steps)
            workflow['steps'] = workflow['settings']['workflow_steps'] = req.steps
        requested_resolution = req.resolution
        safe_resolution = compatible_resolution(
            req.resolution, req.duration, capacity, verified_depth=req.depth_control,
        )
        req = replace(req, resolution=safe_resolution)
        streaming = (use_reference_streaming(req, workflow, capacity, configured_mode)
                     and (self._comfy.supports_reference_streaming() is True
                          or (expected_native_runtime(ROOT_DIR) and not self._comfy._is_ready())))
        # 视频参考始终启用分块保护；纯图片在16GB及以上保留Sage快速路径，
        # 不因手选H3预设或Turbo+Sage而误加慢速分块。深度/导演专用路径保持保护。
        sage_images = (capacity is not None and capacity >= 15.5
                       and configured_mode in {'sage_attention', 'turbo_8step_sage'}
                       and not req.depth_control and not req.reference_videos
                       and not (workflow and workflow['settings'].get('director')))
        if req.reference_videos or (not streaming and not sage_images
                                   and (capacity is None or capacity <= LOW_VRAM_GPU_LIMIT_GB)):
            req = replace(req, memory_chunk_rows=low_vram_depth_chunk_rows(req) or 2048)
        adjustment = (
            f"显存保护：已从 {requested_resolution} 调整为 {req.resolution}，保留时长"
            if req.resolution != requested_resolution else ""
        )
        from .external_models import load_settings
        external_models = workflow['settings'] if workflow else load_settings(ROOT_DIR)['h3']
        selected_mode = configured_mode
        if external_models.get('director'):
            selected_mode = 'standard'
        if workflow:
            selected_mode = 'sage_attention' if selected_mode in {'sage_attention', 'turbo_8step_sage'} else 'standard'
        if selected_mode == "vsa_4step":
            from .h3_vsa import validate_request
            validate_request(req, nsfw_enabled() or bool(external_models.get('loras')))
        if req.mode == 'references' and selected_mode in {'turbo_8step','turbo_8step_sage'}:
            selected_mode = 'sage_attention' if selected_mode.endswith('sage') else 'standard'
        if memory_chunk_rows(req) and selected_mode != "vsa_4step":
            selected_mode = 'turbo_8step' if selected_mode.startswith('turbo_8step') else 'standard'
        selected_nsfw_profile = (
            None if workflow or (req.mode == "references" and req.reference_model == "fl2va")
            else resolve_nsfw_profile(req.mode, nsfw_enabled(), configured_nsfw_profile())
        )
        selected_nsfw = selected_nsfw_profile is not None
        if selected_mode == "vsa_4step":
            req = replace(req, steps=4, memory_chunk_rows=None)
        if selected_mode in {"turbo_8step", "turbo_8step_sage"}:
            req = replace(req, steps=8)
        from .camera_guide import prepare as prepare_camera_guide
        from .config import COMFY_INPUT_DIR
        user_brief = str(data.get("user_brief") or "")[:10000]
        prompt_plan = data.get("prompt_plan") if isinstance(data.get("prompt_plan"), dict) else {}
        render_req, prompt_plan = prepare_camera_guide(
            req, user_brief or req.prompt, prompt_plan, ROOT_DIR, COMFY_INPUT_DIR,
            acceleration_mode=selected_mode,
        )
        prompt = build_prompt(
            render_req,
            acceleration_mode=selected_mode,
            nsfw_enabled=selected_nsfw,
            nsfw_profile=selected_nsfw_profile,
        )
        if external_models.get('director'):
            from .favorite_director import adapt
            prompt = adapt(prompt, render_req)
        validate_acceleration_prompt(
            prompt,
            selected_mode,
            nsfw_enabled=selected_nsfw,
            nsfw_profile=selected_nsfw_profile,
        )
        job = Job(
            id=request_id or str(uuid.uuid4()),
            mode=req.mode,
            prompt=req.prompt,
            user_brief=user_brief,
            prompt_plan=prompt_plan,
            resolution=req.resolution,
            requested_resolution=requested_resolution,
            resolution_adjustment=adjustment,
            message=adjustment or "等待开始",
            duration=req.duration,
            steps=req.steps,
            seed=req.seed,
            first_frame=req.first_frame,
            last_frame=req.last_frame,
            reference_images=req.reference_images,
            reference_videos=req.reference_videos,
            reference_audios=req.reference_audios,
            depth_control=req.depth_control,
            control_video=req.control_video,
            control_strength=req.control_strength,
            reference_model=req.reference_model,
            acceleration_mode=selected_mode,
            nsfw_enabled=selected_nsfw,
            nsfw_profile=selected_nsfw_profile,
            external_models=external_models,
            workflow={k: workflow[k] for k in ('id', 'name', 'family', 'steps', 'cfg')} if workflow else None,
        )
        from .config import OUTPUT_DIR
        from .local_assistant_residency import release_for_generation as release_assistant
        release_assistant(OUTPUT_DIR)
        self._store.save(asdict(job))
        with self._lock:
            if not external_models.get('pending_workflow_resources'):
                reserve_video(OUTPUT_DIR, job.id)
            self._job_order[job.id] = self._next_order
            self._next_order += 1
            self._jobs[job.id] = job
        try:
            future = self._executor.submit(self._run, job.id, prompt, req)
            future.add_done_callback(lambda _: finish_video(OUTPUT_DIR, job.id))
        except RuntimeError as exc:
            finish_video(OUTPUT_DIR, job.id)
            self._update(job.id, status="error", message="提交视频任务失败", error=str(exc))
            raise
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None:
            return job
        record = self._store.get(job_id)
        return _job_from_record(record) if record else None

    def cancel(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                stored = self._store.get(job_id)
                return _job_from_record(stored) if stored else None
            if job.status in {"done", "error", "canceled"}:
                return job
            prompt_id = self._prompt_ids.get(job_id)
            if not prompt_id:
                self._mark_canceled(job)
                return job
        try:
            if not self._client_for_job(job_id).cancel_prompt(prompt_id):
                # ComfyUI 已无该排队或运行任务，由生成线程读取后端终态。
                return job
        except Exception:
            logging.exception("Failed to cancel ComfyUI prompt %s for job %s", prompt_id, job_id)
            return job
        with self._lock:
            if job.status in {"running", "error"} and self._jobs.get(job_id) is job:
                self._mark_canceled(job)
        return job

    def _mark_canceled(self, job: Job) -> None:
        completed = time()
        self._update(job.id, status="canceled", message="已取消", completed_at=completed,
                     elapsed_seconds=max(0, completed - job.started_at) if job.started_at else None)
        from .config import OUTPUT_DIR
        finish_video(OUTPUT_DIR, job.id)

    def queue_details(self, job_id: str) -> dict:
        with self._lock:
            now = time()
            job = self._jobs.get(job_id)
            running_count = sum(1 for item in self._jobs.values() if item.status == "running")
            queued_jobs = sorted(
                (item for item in self._jobs.values() if item.status == "queued"),
                key=lambda item: self._job_order.get(item.id, 0),
            )
            queued_count = len(queued_jobs)

            if job is None:
                return {
                    "queue_position": None,
                    "jobs_ahead": None,
                    "queued_count": queued_count,
                    "running_count": running_count,
                    "run_seconds": None,
                    "warning": None,
                }

            if job.status == "queued":
                queue_position = next(
                    (index + 1 for index, item in enumerate(queued_jobs) if item.id == job_id),
                    None,
                )
                jobs_ahead = running_count + max(0, (queue_position or 1) - 1)
                run_seconds = None
            elif job.status == "running":
                queue_position = 0
                jobs_ahead = 0
                run_seconds = max(0, now - (job.started_at or now))
            else:
                queue_position = None
                jobs_ahead = None
                run_seconds = (
                    max(0, (job.completed_at or now) - job.started_at)
                    if job.started_at
                    else None
                )

            return {
                "queue_position": queue_position,
                "jobs_ahead": jobs_ahead,
                "queued_count": queued_count,
                "running_count": running_count,
                "run_seconds": run_seconds,
                "warning": _timing_warning(job.status, run_seconds),
            }

    def status_summary(self) -> dict:
        backend = self._comfy.probe()
        ready = backend["ready"]
        startup = self._comfy.startup_status()
        if startup.get("state") in {"checking_dependencies", "preparing_dependencies", "failed", "restarting"} or startup.get("restarting"):
            ready = False
        try:
            selected_mode = acceleration_mode()
            selected_nsfw = nsfw_enabled()
            selected_nsfw_profile = configured_nsfw_profile()
            acceleration_error = None
        except ValueError as exc:
            selected_mode = None
            selected_nsfw = None
            selected_nsfw_profile = None
            acceleration_error = str(exc)
        node_check = {"ok": False, "missing": [backend["message"]]}
        if acceleration_error:
            node_check = {"ok": False, "missing": [acceleration_error]}
        elif ready:
            try:
                node_check = self._comfy.check_h3_nodes(
                    acceleration_mode=selected_mode,
                    nsfw_enabled=selected_nsfw,
                    nsfw_profile=selected_nsfw_profile,
                    max_age=30,
                    allow_vsa_preparation=True,
                )
            except Exception as exc:
                node_check = {"ok": False, "missing": [str(exc)]}
        with self._lock:
            queued_count = sum(1 for item in self._jobs.values() if item.status == "queued")
            running_count = sum(1 for item in self._jobs.values() if item.status == "running")
        return {
            "ready": ready,
            "backend": backend,
            "backend_start": startup,
            "h3_nodes": node_check,
            "acceleration_mode": selected_mode,
            "acceleration_error": acceleration_error,
            "nsfw_enabled": selected_nsfw,
            "nsfw_profile": selected_nsfw_profile,
            "queue": {
                "queued_count": queued_count,
                "running_count": running_count,
                "unlimited_waiting": True,
            },
            "works_count": self._library.count_videos(),
        }

    def free_backend_cache(self) -> dict:
        with self._lock:
            running_count = sum(1 for item in self._jobs.values() if item.status == "running")
        if running_count:
            raise RuntimeError("当前有任务正在生成，请等待任务结束后再释放后端缓存")
        return self._comfy.free_memory()

    def start_backend(self) -> dict:
        self._comfy.ensure_running()
        node_check = self._comfy.check_h3_nodes(allow_vsa_preparation=True)
        if not node_check["ok"]:
            raise RuntimeError("当前 ComfyUI 缺少 H3 节点: " + ", ".join(node_check["missing"]))
        return {
            "ok": True,
            "message": f"ComfyUI 已启动，当前使用 {_acceleration_label(node_check.get('acceleration_mode'))}方案",
            "h3_nodes": node_check,
        }

    def request_backend_start(self) -> dict:
        state = self._comfy.request_start()
        return {
            "ok": state["state"] != "failed",
            "message": state["message"],
            "backend_start": state,
        }

    def request_backend_restart(self) -> dict:
        state = self._comfy.request_restart()
        return {"ok": state["state"] != "failed", "message": state["message"], "backend_start": state}

    def add_saved_work(self, work: WorkItem) -> None:
        self._library.add(work)

    def list_works(self) -> list[dict]:
        return self._library.list()

    def count_works(self) -> int:
        return self._library.count_videos()

    def list_videos(self, offset: int = 0, limit: int = 100, order: str = "desc") -> dict:
        return self._library.list_videos(offset=offset, limit=limit, order=order)

    def page_works(self, offset: int = 0, limit: int = 24, order: str = "desc", query: str = "", *, image_items: list[dict] | None = None, include_videos: bool = True, upscaled_only: bool = False, ratings: dict[str, int] | None = None, rating: int | None = None) -> dict:
        allowed = self._store.matching_outputs(query) if query else None
        page = self._library.list_videos(offset=offset, limit=limit, order=order, allowed_outputs=allowed, query=query, extra_items=image_items, include_videos=include_videos, upscaled_only=upscaled_only, ratings=ratings, rating=rating)
        outputs = [item["output"] for item in page["items"] if item.get("media_type") != "image"]
        metadata = self._store.output_metadata(list(dict.fromkeys(outputs + [unquote(output) for output in outputs])))
        for item in page["items"]:
            if item.get("media_type") == "image":
                continue
            saved = metadata.get(item["output"]) or metadata.get(unquote(item["output"]))
            if saved:
                item.update({**saved, "filename": item["filename"], "output": item["output"], "has_metadata": True})
        return page

    def completed_since(self, since: float) -> int:
        return self._store.completed_since(since)

    def list_active_jobs(self) -> list[dict]:
        with self._lock:
            now = time()
            running_count = sum(1 for item in self._jobs.values() if item.status == "running")
            queued_jobs = sorted(
                (item for item in self._jobs.values() if item.status == "queued"),
                key=lambda item: self._job_order.get(item.id, 0),
            )
            queue_positions = {item.id: index + 1 for index, item in enumerate(queued_jobs)}
            active_jobs = sorted(
                (item for item in self._jobs.values() if item.status in {"queued", "running"}),
                key=lambda item: self._job_order.get(item.id, 0),
            )

            items = []
            for job in active_jobs:
                data = asdict(job)
                if job.status == "queued":
                    queue_position = queue_positions.get(job.id)
                    jobs_ahead = running_count + max(0, (queue_position or 1) - 1)
                    run_seconds = None
                else:
                    queue_position = 0
                    jobs_ahead = 0
                    run_seconds = max(0, now - (job.started_at or now))
                data.update(
                    {
                        "queue_position": queue_position,
                        "jobs_ahead": jobs_ahead,
                        "run_seconds": run_seconds,
                        "warning": _timing_warning(job.status, run_seconds),
                    }
                )
                items.append(data)
            return items

    def list_job_history(
        self,
        offset: int = 0,
        limit: int = 100,
        status: str | None = None,
        order: str = "desc",
    ) -> dict:
        page = self._store.list(offset=offset, limit=limit, status=status, order=order)
        self.enrich_job_outputs(page["items"])
        return page

    def enrich_job_outputs(self, items: list[dict]) -> None:
        imported = []
        sources = []
        for item in items:
            if item.get("output"):
                item["output_available"] = self._output_is_available(item["output"])
            upscale = item.get('upscale')
            if upscale and upscale.get('output') and not self._output_is_available(upscale['output']):
                item['upscale'] = None
            output = unquote(item.get('output') or '')
            if item.get('output_available') and not item.get('upscale') and Path(output).suffix.lower() == '.mp4':
                sources.append((item, Path(output).stem))
            if item.get('output_available') and item['id'].startswith('file:') and item.get('elapsed_seconds') is None and not item.get('started_at'):
                imported.append((item, output))
        variants = latest_upscaled_outputs(WEB_OUTPUT_DIR, {stem for _, stem in sources})
        for item, stem in sources:
            if stem in variants:
                item['upscale'] = {'status': 'done', 'output': variants[stem]}
        if imported:
            self._restore_imported_elapsed_times(imported)

    def _restore_imported_elapsed_times(self, imported: list[tuple[dict, str]]) -> None:
        outputs = list(dict.fromkeys(value for item, decoded in imported for value in (item['output'], decoded)))
        timings = self._store.output_elapsed_times(outputs)
        archive = ROOT_DIR / 'config/remote-node-tasks.json'
        try:
            stat = archive.stat()
            archived = _archived_video_elapsed_times(archive, (stat.st_mtime_ns, stat.st_size))
        except (OSError, ValueError):
            archived = {}
        for item, output in imported:
            seconds = timings.get(item['output'], timings.get(output, archived.get(Path(output).name)))
            if seconds is not None:
                item['elapsed_seconds'] = seconds

    @staticmethod
    def _output_is_available(output: str | None) -> bool:
        normalized = unquote(output or "").strip().replace("\\", "/")
        prefix = "/outputs/"
        if not normalized.startswith(prefix):
            return False
        relative = normalized[len(prefix):]
        if not relative or ".." in relative.split("/"):
            return False
        root = WEB_OUTPUT_DIR.resolve()
        try:
            path = (WEB_OUTPUT_DIR / relative).resolve()
            path.relative_to(root)
        except ValueError:
            return False
        return path.is_file()

    def delete_work(self, work_id: str) -> bool:
        fallback = None
        filename = work_id[len("file:"):] if work_id.startswith("file:") else ""
        if not filename:
            saved = self._store.get(work_id)
            if saved and saved.get("status") == "done" and (saved.get("output") or "").startswith("/outputs/"):
                filename = saved["output"][len("/outputs/"):]
                # 兼容旧记录中的 URL 编码以及直接保存的文件名。
                if Path(filename).name != filename or not (WEB_OUTPUT_DIR / filename).is_file():
                    filename = unquote(filename)
        if filename and Path(filename).name == filename and (WEB_OUTPUT_DIR / filename).is_file():
            fallback = {"id": work_id, "filename": filename}
        return self._library.delete(work_id, fallback=fallback)

    def forget_transferred(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status != 'done':
                raise ValueError('任务完成后才能清理已转移记录')
            self._store.forget_transferred(job_id)
            self._jobs.pop(job_id, None)
            self._job_order.pop(job_id, None)
            self._prompt_ids.pop(job_id, None)

    def _migrate_legacy_history(self) -> int:
        offset = 0
        imported = 0
        while True:
            page = self._library.list_videos(offset=offset, limit=100, order="asc")
            imported += self._store.import_completed(page["items"])
            if not page["has_more"]:
                return imported
            offset = page["next_offset"]

    def _run(self, job_id: str, prompt: dict, req: H3Request) -> None:
        from .config import OUTPUT_DIR
        from .clone_depth_runtime import check_canceled
        preparing = False
        upscale_settings = None
        try:
            pending = self._jobs[job_id].external_models.get('pending_workflow_resources')
            if pending:
                preparing = True
                from .h3_auto_acceleration import prepare_workflow_resources
                self._update(job_id, status='running', started_at=time(), message='正在自动补齐工作流资源')
                prepare_workflow_resources(ROOT_DIR, pending,
                    lambda p, m: self._model_progress(job_id, self._jobs[job_id].external_models.get('workflow_name', '视频工作流'), p, m),
                    lambda: self._is_canceled(job_id))
                preparing = False
            if self._is_canceled(job_id):
                return
            if pending:
                reserve_video(OUTPUT_DIR, job_id)
            lock_wait = 6 * 3600 if memory_chunk_rows(req) else 7200
            with video_gpu_slot(OUTPUT_DIR, lambda: self._update(
                job_id, message="等待图片任务完成后继续视频生成",
            ), timeout=lock_wait, check=lambda: check_canceled(lambda: self._is_canceled(job_id))):
                upscale_settings = self._run_locked(job_id, prompt, req)
        except Exception as exc:
            if not self._is_canceled(job_id):
                self._update(job_id, status='error', message='工作流资源准备失败' if preparing else '等待GPU执行失败', error=str(exc))
        finally:
            finish_video(OUTPUT_DIR, job_id)
        if self._queue_upscale is not None and upscale_settings is not None:
            self._enqueue_completed_upscale(job_id, upscale_settings)

    def _enqueue_completed_upscale(self, job_id: str, settings: dict) -> None:
        job = self.get(job_id)
        if job is None or job.status != 'done' or not job.output:
            return

        def finish(future: Future[Path]) -> None:
            try:
                path = future.result()
            except Exception as error:
                message = str(error).partition('\n')[0] or '超分已中断'
                self._record_upscale(job_id, {'status': 'failed', 'error': message})
            else:
                self._record_upscale(job_id, {'status': 'done', 'output': f'/outputs/{quote(path.name)}'})

        try:
            future = self._queue_upscale(Path(job.output).name, settings)
        except Exception as error:
            self._record_upscale(job_id, {'status': 'failed', 'error': str(error) or '超分无法入队'})
        else:
            future.add_done_callback(finish)

    def _record_upscale(self, job_id: str, upscale: dict) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != 'done':
                return
            updated_at = time()
            self._store.update_upscale(job_id, upscale, updated_at)
            job.upscale = upscale
            job.updated_at = updated_at

    def _model_progress(self, job_id: str, model: str, percent: int, message: str) -> None:
        phase = 'verify' if any(word in message for word in ('校验', '验证')) else 'download' if '下载' in message else 'prepare'
        self._update(job_id, progress=percent, message=message, model_preparation={
            'model': model, 'phase': phase, 'percent': max(0, min(100, percent)), 'message': message})

    def _run_locked(self, job_id: str, prompt: dict, req: H3Request) -> dict | None:
        if self._is_canceled(job_id):
            return
        self._update(
            job_id,
            status="running",
            message="正在准备 H3 生成任务",
            started_at=self._jobs[job_id].started_at or time(),
        )
        comfy = self._client_for_job(job_id)
        try:
            from .config import OUTPUT_DIR
            if self._jobs[job_id].external_models.get('director'):
                from .gpu_scheduler import release_local_models_for_auxiliary
                release_local_models_for_auxiliary(OUTPUT_DIR, self._comfy)
                comfy.prepare_runtime()
                comfy.ensure_running()
                comfy.stage_inputs(req)
            release_image_models(OUTPUT_DIR, comfy)
            with self._lock:
                selected_mode = self._jobs[job_id].acceleration_mode
                selected_nsfw = bool(self._jobs[job_id].nsfw_enabled)
                selected_nsfw_profile = self._jobs[job_id].nsfw_profile
            if selected_mode == "vsa_4step":
                self._comfy.prepare_vsa_model(
                    emit=lambda percent, message: self._model_progress(job_id, 'FastH3 VSA', percent, message),
                    canceled=lambda: self._is_canceled(job_id),
                )
                if self._is_canceled(job_id):
                    return
                self._update(job_id, progress=0, message="VSA 专用模型已就绪，正在启动四步生成")
            self._update(job_id, model_preparation=None, progress=0)
            tail_seconds = self._store.generation_tail_seconds(asdict(self._jobs[job_id]))
            try:
                output = comfy.run_prompt(
                    prompt,
                    timeout_seconds=6 * 3600 if memory_chunk_rows(req) else 7200,
                    external_models=self._jobs[job_id].external_models,
                    expected_acceleration_mode=selected_mode,
                    expected_nsfw_enabled=selected_nsfw,
                    expected_nsfw_profile=selected_nsfw_profile,
                    on_model_preparation=lambda percent, message: self._model_progress(job_id, 'H3 基础模型', percent, message),
                    canceled=lambda: self._is_canceled(job_id),
                    on_submitted=lambda prompt_id: self._on_prompt_submitted(job_id, prompt_id),
                    on_progress=lambda percent, message: self._update(job_id, progress=percent, message=message),
                    on_timing=lambda timing, reference_model=req.reference_model: self._update(
                        job_id, sampling_timing={**timing, "reference_model": reference_model},
                    ),
                    tail_seconds=tail_seconds,
                )
            except ComfyError as exc:
                if any(marker in str(exc).lower() for marker in ("out of memory", "outofmemoryerror")):
                    raise ComfyError(
                        f"显存不足：{req.resolution} 生成失败。已保留所选生成参数，"
                        "未自动降档或重试。请释放其他程序的显存，或自行调整参数后重新生成。"
                    ) from exc
                raise
            upscale_settings = None
            if self._queue_upscale is not None:
                try:
                    settings = load_upscale_settings(ROOT_DIR)
                    if settings.get('auto_upscale') is True:
                        upscale_settings = settings
                except (OSError, TypeError, ValueError):
                    logging.exception('读取自动超分设置失败，已保存生成原片')
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None or job.status == "canceled":
                    Path(output).unlink(missing_ok=True)
                    return
                output = promote_generated_video(Path(output), WEB_OUTPUT_DIR)
                output_url = f"/outputs/{output.name}"
                completed_at = time()
                elapsed_seconds = max(0, completed_at - (job.started_at or completed_at))
                self._library.add(WorkItem(
                    id=job_id, output=output_url, filename=output.name, prompt=req.prompt,
                    resolution=req.resolution, duration=req.duration, steps=req.steps, seed=req.seed,
                    mode=req.mode, first_frame=req.first_frame, last_frame=req.last_frame,
                    reference_images=list(req.reference_images), reference_videos=list(req.reference_videos),
                    reference_audios=list(req.reference_audios), created_at=job.created_at,
                    completed_at=completed_at, elapsed_seconds=elapsed_seconds,
                    user_brief=job.user_brief, prompt_plan=job.prompt_plan,
                ))
                self._update(
                    job_id,
                    status="done",
                    message="生成完成" + (f"；{job.resolution_adjustment}" if job.resolution_adjustment else ""),
                    output=output_url,
                    upscale={'status': 'running'} if upscale_settings is not None else None,
                    completed_at=completed_at,
                    elapsed_seconds=elapsed_seconds,
                )
            return upscale_settings
        except Exception as exc:
            if self._is_canceled(job_id):
                return
            completed_at = time()
            with self._lock:
                started_at = self._jobs[job_id].started_at
            self._update(
                job_id,
                status="error",
                message="生成失败",
                error=f"{exc}\n{traceback.format_exc()}",
                completed_at=completed_at,
                elapsed_seconds=max(0, completed_at - started_at) if started_at else None,
            )
        finally:
            # 成功任务保留模型供连续视频复用；异常清理仍在 GPU 锁内执行。
            if self._jobs[job_id].external_models.get('director'):
                try:
                    comfy.release_models_for_switch()
                    (OUTPUT_DIR/'runtime/video-model-resident.json').unlink(missing_ok=True)
                except Exception:
                    logging.exception('Director backend cache cleanup failed')
            if (job_id in self._prompt_ids and self._jobs[job_id].status != "done"
                    and free_gpu_cache_after_task()):
                try:
                    comfy.release_cache_between_jobs()
                except Exception:
                    logging.exception("H3 cache cleanup failed for job %s", job_id)
            with self._lock:
                self._prompt_ids.pop(job_id, None)

    def _on_prompt_submitted(self, job_id: str, prompt_id: str) -> None:
        from .config import OUTPUT_DIR
        mark_video_models(OUTPUT_DIR)
        with self._lock:
            self._prompt_ids[job_id] = prompt_id
            canceled = self._jobs[job_id].status == "canceled"
        if canceled:
            self._client_for_job(job_id).cancel_prompt(prompt_id)
            return
        self._update(job_id, message="H3 已接收任务，正在生成视频", model_preparation=None, progress=0)

    def _client_for_job(self, job_id):
        if self._jobs[job_id].external_models.get('director'):
            from .favorite_director import FavoriteDirectorClient
            return FavoriteDirectorClient(ROOT_DIR)
        return self._comfy

    def _update(self, job_id: str, **changes) -> None:
        if changes.get('status') in {'done', 'error', 'canceled', 'failed'}:
            changes['model_preparation'] = None
        with self._lock:
            job = self._jobs[job_id]
            if job.status == "canceled" and changes.get("status") != "canceled":
                return
            for key, value in changes.items():
                setattr(job, key, value)
            job.updated_at = time()
            record = asdict(job)
        self._store.save(record)

    def clear_failed_jobs(self, retained_ids=()) -> list[str]:
        missing_output_ids = [
            job_id
            for job_id, output in self._store.completed_outputs()
            if job_id not in retained_ids and not self._output_is_available(output)
        ]
        with self._lock:
            deleted = self._store.clear_failed(missing_output_ids)
            for job_id in deleted:
                self._jobs.pop(job_id, None)
        return deleted

    def _is_canceled(self, job_id: str) -> bool:
        with self._lock:
            return self._jobs.get(job_id, None) is not None and self._jobs[job_id].status == "canceled"


def _timing_warning(status: str, run_seconds: float | None) -> dict | None:
    if status == "running" and run_seconds is not None and run_seconds >= LONG_RUN_SECONDS:
        return {
            "level": "slow",
            "kind": "long_running",
            "message": "当前任务已超出常规生成耗时，但 H3 仍可能最终完成，请结合 GPU 占用和 ComfyUI 日志判断",
        }
    return None


def _acceleration_label(mode: str | None) -> str:
    return {
        "standard": "标准",
        "sage_attention": "SageAttention",
        "vsa_4step": "FastH3 VSA 四步预览",
        "turbo_8step": "Turbo 8-step LoRA",
        "turbo_8step_sage": "Turbo 8-step + SageAttention",
    }.get(mode or "", "标准")


def _job_from_record(record: dict) -> Job:
    values = {item.name: record.get(item.name) for item in fields(Job)}
    values["reference_images"] = tuple(values.get("reference_images") or ())
    values["reference_videos"] = tuple(values.get("reference_videos") or ())
    values["reference_audios"] = tuple(values.get("reference_audios") or ())
    return Job(**values)
