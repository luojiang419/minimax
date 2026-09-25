from __future__ import annotations

from uuid import uuid4
from threading import Lock
from time import monotonic
import httpx

BASE = "https://cp.compshare.cn/minimax/v2"


class Upstream:
    def __init__(self, key: str, mode: str, mock_points: int, balance_mode: str | None = None):
        self.key, self.mode, self.mock_points = key, mode, mock_points
        self.balance_mode = balance_mode or mode
        self.mock_tasks: dict[str, dict] = {}
        self._balance_lock = Lock()
        self._balance_cache: tuple[float, dict] | None = None

    def _request(self, method: str, path: str, json_body: dict | None = None) -> dict:
        if self.mode != "real" and not (self.balance_mode == "real" and method == "GET" and path == "/query/point_usage_summary"):
            raise RuntimeError("mock 模式不发送网络请求")
        with httpx.Client(timeout=httpx.Timeout(120, connect=15)) as client:
            response = client.request(method, BASE + path, headers={"Authorization": f"Bearer {self.key}", "Accept": "application/json"}, json=json_body)
            response.raise_for_status()
            return response.json()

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

    def submit(self, payload: dict) -> dict:
        if self.mode == "mock":
            task_id = str(uuid4())
            self.mock_tasks[task_id] = {"id": task_id, "status": "queued", "resolution": payload["resolution"], "duration": payload["duration"]}
            return {"task_id": task_id}
        return self._request("POST", "/video_generation", payload)

    def task(self, task_id: str) -> dict:
        if self.mode == "mock":
            return {"task": self.mock_tasks[task_id]}
        return self._request("GET", f"/query/video_generation/{task_id}")

    def cancel(self, task_id: str) -> dict:
        if self.mode == "mock":
            self.mock_tasks[task_id]["status"] = "cancelled"
            return {"ok": True}
        return self._request("DELETE", f"/video_generation/{task_id}")
