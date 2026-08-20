from __future__ import annotations

import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Lock
from time import time

from .comfy_client import ComfyClient
from .h3_workflow import H3Request, build_prompt, sanitize_request
from .library import WorkItem, WorkLibrary


@dataclass
class Job:
    id: str
    status: str = "queued"
    message: str = "等待开始"
    created_at: float = field(default_factory=time)
    started_at: float | None = None
    updated_at: float = field(default_factory=time)
    output: str | None = None
    error: str | None = None
    completed_at: float | None = None
    elapsed_seconds: float | None = None
    mode: str = "keyframes"
    prompt: str = ""
    resolution: str = ""
    duration: float = 0
    steps: int = 0
    seed: int | None = None
    first_frame: str | None = None
    last_frame: str | None = None
    reference_images: tuple[str, ...] = ()


LONG_WAIT_SECONDS = 20 * 60
LONG_RUN_SECONDS = 20 * 60


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._job_order: dict[str, int] = {}
        self._next_order = 0
        self._lock = Lock()
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._comfy = ComfyClient()
        self._library = WorkLibrary()

    def create(self, data: dict) -> Job:
        req = sanitize_request(data)
        prompt = build_prompt(req)
        job = Job(
            id=str(uuid.uuid4()),
            mode=req.mode,
            prompt=req.prompt,
            resolution=req.resolution,
            duration=req.duration,
            steps=req.steps,
            seed=req.seed,
            first_frame=req.first_frame,
            last_frame=req.last_frame,
            reference_images=req.reference_images,
        )
        with self._lock:
            self._job_order[job.id] = self._next_order
            self._next_order += 1
            self._jobs[job.id] = job
        self._executor.submit(self._run, job.id, prompt, req)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in {"done", "error", "canceled"}:
                return job
            job.status = "canceled"
            job.message = "已取消"
            job.completed_at = time()
            job.updated_at = time()
            return job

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
                    "wait_seconds": None,
                    "run_seconds": None,
                    "warning": None,
                }

            if job.status == "queued":
                queue_position = next(
                    (index + 1 for index, item in enumerate(queued_jobs) if item.id == job_id),
                    None,
                )
                jobs_ahead = running_count + max(0, (queue_position or 1) - 1)
                wait_seconds = max(0, now - job.created_at)
                run_seconds = None
            elif job.status == "running":
                queue_position = 0
                jobs_ahead = 0
                wait_seconds = max(0, (job.started_at or now) - job.created_at)
                run_seconds = max(0, now - (job.started_at or now))
            else:
                queue_position = None
                jobs_ahead = None
                wait_seconds = max(0, ((job.started_at or job.completed_at or now) - job.created_at))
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
                "wait_seconds": wait_seconds,
                "run_seconds": run_seconds,
                "warning": _timing_warning(job.status, wait_seconds, run_seconds),
            }

    def status_summary(self) -> dict:
        backend = self._comfy.probe()
        ready = backend["ready"]
        node_check = {"ok": False, "missing": [backend["message"]]}
        if ready:
            try:
                node_check = self._comfy.check_h3_nodes()
            except Exception as exc:
                node_check = {"ok": False, "missing": [str(exc)]}
        with self._lock:
            queued_count = sum(1 for item in self._jobs.values() if item.status == "queued")
            running_count = sum(1 for item in self._jobs.values() if item.status == "running")
        return {
            "ready": ready,
            "backend": backend,
            "h3_nodes": node_check,
            "queue": {
                "queued_count": queued_count,
                "running_count": running_count,
                "unlimited_waiting": True,
            },
            "works_count": len(self._library.list()),
        }

    def free_backend_cache(self) -> dict:
        with self._lock:
            running_count = sum(1 for item in self._jobs.values() if item.status == "running")
        if running_count:
            raise RuntimeError("当前有任务正在生成，请等待任务结束后再释放后端缓存")
        return self._comfy.free_memory()

    def list_works(self) -> list[dict]:
        return self._library.list()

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
                    wait_seconds = max(0, now - job.created_at)
                    run_seconds = None
                else:
                    queue_position = 0
                    jobs_ahead = 0
                    wait_seconds = max(0, (job.started_at or now) - job.created_at)
                    run_seconds = max(0, now - (job.started_at or now))
                data.update(
                    {
                        "queue_position": queue_position,
                        "jobs_ahead": jobs_ahead,
                        "wait_seconds": wait_seconds,
                        "run_seconds": run_seconds,
                        "warning": _timing_warning(job.status, wait_seconds, run_seconds),
                    }
                )
                items.append(data)
            return items

    def delete_work(self, work_id: str) -> bool:
        return self._library.delete(work_id)

    def _run(self, job_id: str, prompt: dict, req: H3Request) -> None:
        if self._is_canceled(job_id):
            return
        self._update(
            job_id,
            status="running",
            message="正在启动隐藏 ComfyUI 后端并加载 H3 模型",
            started_at=time(),
        )
        try:
            output = self._comfy.run_prompt(prompt)
            if self._is_canceled(job_id):
                return
            output_url = f"/outputs/{Path(output).name}"
            completed_at = time()
            with self._lock:
                created_at = self._jobs[job_id].created_at
            elapsed_seconds = max(0, completed_at - created_at)
            self._library.add(
                WorkItem(
                    id=job_id,
                    output=output_url,
                    filename=Path(output).name,
                    prompt=req.prompt,
                    resolution=req.resolution,
                    duration=req.duration,
                    steps=req.steps,
                    seed=req.seed,
                    mode=req.mode,
                    first_frame=req.first_frame,
                    last_frame=req.last_frame,
                    reference_images=list(req.reference_images),
                    created_at=created_at,
                    completed_at=completed_at,
                    elapsed_seconds=elapsed_seconds,
                )
            )
            self._update(
                job_id,
                status="done",
                message="生成完成",
                output=output_url,
                completed_at=completed_at,
                elapsed_seconds=elapsed_seconds,
            )
        except Exception as exc:
            if self._is_canceled(job_id):
                return
            self._update(
                job_id,
                status="error",
                message="生成失败",
                error=f"{exc}\n{traceback.format_exc()}",
            )

    def _update(self, job_id: str, **changes) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job.status == "canceled" and changes.get("status") != "canceled":
                return
            for key, value in changes.items():
                setattr(job, key, value)
            job.updated_at = time()

    def _is_canceled(self, job_id: str) -> bool:
        with self._lock:
            return self._jobs.get(job_id, None) is not None and self._jobs[job_id].status == "canceled"


def _timing_warning(status: str, wait_seconds: float | None, run_seconds: float | None) -> dict | None:
    if status == "running" and run_seconds is not None and run_seconds >= LONG_RUN_SECONDS:
        return {
            "level": "slow",
            "kind": "long_running",
            "message": "当前任务已超出常规生成耗时，但 H3 仍可能最终完成，请结合 GPU 占用和 ComfyUI 日志判断",
        }
    if status == "queued" and wait_seconds is not None and wait_seconds >= LONG_WAIT_SECONDS:
        return {
            "level": "slow",
            "kind": "long_waiting",
            "message": "当前任务排队时间较长，通常是前方任务仍在生成或后端正忙",
        }
    return None
