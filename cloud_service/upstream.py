from __future__ import annotations

from uuid import uuid4
from threading import Lock
from time import monotonic
from copy import deepcopy
import httpx
import re

from .submission_media import prepare_submission, SubmissionRejected

BASE = "https://cp.compshare.cn/minimax/v2"


def estimated_remaining(task: dict) -> int | None:
    value = task.get("estimated_remaining_seconds")
    return value if type(value) is int and 0 <= value <= 2_147_483_647 else None


def normalize_task(task: dict) -> dict:
    """优云实际会以 blocked 结束审核拒绝；保留原始失败说明。"""
    result = dict(task)
    status = str(task.get("status", "")).lower()
    result["status"] = status
    if status in {"blocked", "rejected", "terminated", "error", "aborted", "timed_out"}:
        result["status"] = "failed"
    error = task.get("error")
    if isinstance(error, str):
        result["error"] = {"message": error}
    elif isinstance(error, dict):
        result["error"] = {**error, "message": error.get("message") or error.get("reason") or error.get("detail") or ""}
    else:
        result["error"] = {}
    if result.get("status") == "failed" and not result.get("error", {}).get("message"):
        result["error"] = {"message": "未通过平台内容审查" if status == "blocked" else f"云端任务已终止（{status}）"}
    return result


class Upstream:
    def __init__(self, key: str, mode: str, mock_points: int, balance_mode: str | None = None):
        self.key, self.mode, self.mock_points = key, mode, mock_points
        self.balance_mode = balance_mode or mode
        self.mock_tasks: dict[str, dict] = {}
        self._balance_lock = Lock()
        self._balance_cache: tuple[float, dict] | None = None
        self._packages_lock = Lock()
        self._packages_cache: tuple[float, dict] | None = None

    def _request(self, method: str, path: str, json_body: dict | None = None, *, idempotency_key: str | None = None) -> dict:
        if self.mode != "real" and not (self.balance_mode == "real" and method == "GET" and path in {"/query/point_usage_summary", "/query/point_packages"}):
            raise RuntimeError("mock 模式不发送网络请求")
        with httpx.Client(timeout=httpx.Timeout(120, connect=15)) as client:
            headers = {"Authorization": f"Bearer {self.key}", "Accept": "application/json"}
            if idempotency_key:
                headers["Idempotency-Key"] = idempotency_key
            response = client.request(method, BASE + path, headers=headers, json=json_body)
            try:
                data = response.json()
            except ValueError:
                response.raise_for_status()
                raise RuntimeError("优云智算返回了无效 JSON") from None
            if not isinstance(data, dict):
                raise RuntimeError("优云智算返回了无效的响应结构")
            error = data.get("error", {})
            detail = error.get("message") if isinstance(error, dict) else error
            detail = detail or data.get("Message") or data.get("message") or data.get("detail")
            retcode = data.get("RetCode", 0)
            business_error = retcode not in (0, "0", None)
            if response.is_error or data.get("type") == "error" or business_error:
                # 参数/鉴权/限流拒绝可确定未受理；超时和服务内部异常仍需核对，不能一概退款。
                task = data.get("task")
                accepted_id = data.get("task_id") or (task.get("id") if isinstance(task, dict) else None)
                definite = response.status_code in {400, 401, 403, 404, 413, 415, 422, 429}
                definite |= isinstance(error, dict) and error.get("type") in {"bad_request_error", "invalid_request_error", "authentication_error", "permission_error", "rate_limit_error"}
                definite |= str(retcode) in {"220", "230"} and isinstance(detail, str) and bool(re.match(r"Params \[[^\]]+\]", detail))
                kind = SubmissionRejected if definite and not accepted_id else RuntimeError
                code = str(retcode) if business_error else str(response.status_code)
                request_id = data.get("request_uuid") or data.get("request_id")
                suffix = f"（请求 {request_id}）" if isinstance(request_id, str) and len(request_id) <= 128 else ""
                message = detail if isinstance(detail, str) and detail else "请求失败"
                raise kind(f"优云智算 {code}：{message}{suffix}")
            response.raise_for_status()
            return data

    def balance(self, fresh: bool = False) -> dict:
        if self.balance_mode == "mock":
            return {"total_points": self.mock_points, "available_points": self.mock_points, "reserved_points": 0, "mock": True}
        with self._balance_lock:
            cached = self._balance_cache
            if not fresh and cached and monotonic() - cached[0] < 30:
                return dict(cached[1])
            result = self._request("GET", "/query/point_usage_summary")
            values = [result.get(name) for name in ("total_points", "available_points", "reserved_points")]
            if any(type(value) is not int or value < 0 for value in values) or values[1] + values[2] > values[0]:
                raise RuntimeError("优云积分池返回的数据无效")
            self._balance_cache = (monotonic(), result)
            return dict(result)

    def submit(self, payload: dict, *, idempotency_key: str | None = None) -> dict:
        if self.mode == "mock":
            task_id = str(uuid4())
            self.mock_tasks[task_id] = {"id": task_id, "status": "queued", "resolution": payload["resolution"], "duration": payload["duration"]}
            return {"task_id": task_id}
        return self._request("POST", "/video_generation", prepare_submission(payload), idempotency_key=idempotency_key)

    def point_packages(self) -> dict:
        if self.balance_mode == "mock":
            return {"items": [{"id": "mock", "code": "points_free_mock", "name": "模拟积分包",
                              "status": "active", "total_points": self.mock_points,
                              "remaining_points": self.mock_points, "reserved_points": 0,
                              "available_points": self.mock_points, "total_price": 0}], "total": 1, "mock": True}
        with self._packages_lock:
            if self._packages_cache and monotonic() - self._packages_cache[0] < 30:
                return deepcopy(self._packages_cache[1])
            result = self._request("GET", "/query/point_packages")
            if not isinstance(result.get("items"), list) or type(result.get("total")) is not int or result["total"] != len(result["items"]):
                raise RuntimeError("优云积分包返回不完整，无法核对成本")
            self._packages_cache = (monotonic(), deepcopy(result))
            return deepcopy(result)

    def task(self, task_id: str) -> dict:
        if self.mode == "mock":
            return {"task": self.mock_tasks[task_id]}
        return self._request("GET", f"/query/video_generation/{task_id}")

    def cancel(self, task_id: str) -> dict:
        if self.mode == "mock":
            self.mock_tasks[task_id]["status"] = "cancelled"
            return {"ok": True}
        return self._request("DELETE", f"/video_generation/{task_id}")
