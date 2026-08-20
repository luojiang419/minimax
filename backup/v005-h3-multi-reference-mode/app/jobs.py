from __future__ import annotations

import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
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


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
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
            self._jobs[job.id] = job
        self._executor.submit(self._run, job.id, prompt, req)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def status_summary(self) -> dict:
        ready = False
        node_check = {"ok": False, "missing": ["ComfyUI 尚未启动"]}
        try:
            self._comfy.ensure_running()
            ready = True
            node_check = self._comfy.check_h3_nodes()
        except Exception as exc:
            node_check = {"ok": False, "missing": [str(exc)]}
        return {"ready": ready, "h3_nodes": node_check}

    def list_works(self) -> list[dict]:
        return self._library.list()

    def delete_work(self, work_id: str) -> bool:
        return self._library.delete(work_id)

    def _run(self, job_id: str, prompt: dict, req: H3Request) -> None:
        self._update(job_id, status="running", message="正在启动隐藏 ComfyUI 后端并加载 H3 模型")
        try:
            output = self._comfy.run_prompt(prompt)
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
            self._update(
                job_id,
                status="error",
                message="生成失败",
                error=f"{exc}\n{traceback.format_exc()}",
            )

    def _update(self, job_id: str, **changes) -> None:
        with self._lock:
            job = self._jobs[job_id]
            for key, value in changes.items():
                setattr(job, key, value)
            job.updated_at = time()
