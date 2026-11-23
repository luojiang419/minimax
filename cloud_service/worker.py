"""Safe H3 queue worker. Ambiguous upstream submission remains reserved for review."""
from __future__ import annotations

import json
import logging
import time

from sqlalchemy import select

from .app import RATES, wallet_entry
from .config import Config
from .db import CloudJob, Wallet, make_session_factory, utcnow
from .upstream import Upstream, normalize_task, estimated_remaining
from .submission_media import SubmissionRejected

log = logging.getLogger(__name__)


def release(session, job: CloudJob, status: str):
    if job.status in {"succeeded", "failed", "cancelled"}:
        return
    wallet = session.scalar(select(Wallet).where(Wallet.user_id == job.user_id).with_for_update())
    wallet.available += job.quoted_points
    wallet.reserved -= job.quoted_points
    wallet_entry(session, job.user_id, "release", job.id, job.quoted_points, -job.quoted_points)
    job.status = status
    job.charged_points = 0


def settle(session, job: CloudJob, task: dict):
    if job.status in {"succeeded", "failed", "cancelled"}:
        return
    actual_resolution = task.get("resolution") or job.resolution
    seconds = task.get("usage", {}).get("total_seconds") or job.duration
    output = task.get("content", {}).get("url")
    if not isinstance(output, str) or not output.startswith("https://"):
        job.status, job.error = "needs_review", "上游已完成但缺少可下载的视频地址"
        return
    if actual_resolution not in RATES or type(seconds) is not int or seconds < 1:
        job.status, job.error = "needs_review", "上游返回的实际规格无法计费"
        return
    cost = RATES[actual_resolution] * seconds
    if cost > job.quoted_points:
        job.status, job.error = "needs_review", "上游实际消耗超过预占，需要人工核对"
        return
    wallet = session.scalar(select(Wallet).where(Wallet.user_id == job.user_id).with_for_update())
    wallet.available += job.quoted_points - cost
    wallet.reserved -= job.quoted_points
    wallet_entry(session, job.user_id, "settle", job.id, job.quoted_points - cost, -job.quoted_points)
    job.status, job.charged_points, job.resolution = "succeeded", cost, actual_resolution
    job.result_url = output


def run_once(factory, object_dir, upstream: Upstream) -> bool:
    with factory() as session:
        job = session.scalar(select(CloudJob).where(CloudJob.status == "queued").order_by(CloudJob.created_at).with_for_update(skip_locked=True).limit(1))
        if job:
            job.status = "submitting"
            job_id, ref = job.id, job.payload_ref
            session.commit()
        else:
            job_id = ref = None
    if job_id:
        try:
            payload = json.loads((object_dir / ref).read_text(encoding="utf-8"))
            result = upstream.submit(payload, idempotency_key=f"cloud-job-{job_id}")
            upstream_id = result.get("task_id") or result.get("task", {}).get("id")
            if not upstream_id:
                raise ValueError("上游未返回 task_id")
        except SubmissionRejected as error:
            with factory() as session:
                job = session.scalar(select(CloudJob).where(CloudJob.id == job_id).with_for_update())
                if job.status in {"submitting", "cancel_requested"}:
                    release(session, job, "failed")
                    job.error = str(error)
                session.commit()
            log.warning("cloud task submission rejected: %s", job_id)
            return True
        except Exception as error:
            with factory() as session:
                job = session.get(CloudJob, job_id)
                job.status, job.error = "needs_review", f"上游提交结果不确定：{error}"
                session.commit()
            log.exception("cloud task submission needs review: %s", job_id)
            return True
        with factory() as session:
            job = session.get(CloudJob, job_id)
            job.upstream_id, job.status = str(upstream_id), "cancel_requested" if job.status == "cancel_requested" else "running"
            session.commit()
        return True

    with factory() as session:
        job = session.scalar(select(CloudJob).where(CloudJob.status.in_(["running", "cancel_requested"])).order_by(CloudJob.updated_at).with_for_update(skip_locked=True).limit(1))
        if not job:
            return False
        job_id, upstream_id, cancel_requested = job.id, job.upstream_id, job.status == "cancel_requested"
        job.updated_at = utcnow()
        session.commit()
    if not upstream_id:
        with factory() as session:
            job = session.get(CloudJob, job_id)
            job.status, job.error = "needs_review", "缺少上游任务 ID"
            session.commit()
        return True
    if cancel_requested:
        try:
            upstream.cancel(upstream_id)
        except Exception:
            # 已终止任务可能不接受取消，仍须查询终态并释放预占。
            log.exception("cloud task cancel rejected; still querying status: %s", job_id)
    try:
        response = upstream.task(upstream_id)
        task = normalize_task(response.get("task", response))
    except Exception:
        log.exception("cloud task poll failed: %s", job_id)
        return True
    with factory() as session:
        job = session.scalar(select(CloudJob).where(CloudJob.id == job_id).with_for_update())
        if job.status not in {"running", "cancel_requested"}:
            return True
        job.estimated_remaining_seconds = estimated_remaining(task) if task.get("status") not in {"succeeded", "failed", "cancelled"} else 0
        job.eta_updated_at = utcnow()
        if task.get("status") == "succeeded":
            settle(session, job, task)
        elif task.get("status") in {"failed", "cancelled"}:
            release(session, job, "failed" if task["status"] == "failed" else "cancelled")
            job.error = task.get("error", {}).get("message") if isinstance(task.get("error"), dict) else None
        session.commit()
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    config = Config.from_env()
    factory = make_session_factory(config.database_url)
    upstream = Upstream(config.upstream_key, config.upstream_mode, config.mock_points, config.balance_mode)
    while True:
        try:
            work = run_once(factory, config.object_dir, upstream)
        except Exception:
            log.exception("worker iteration failed")
            work = False
        time.sleep(2 if work else 5)


if __name__ == "__main__":
    main()
