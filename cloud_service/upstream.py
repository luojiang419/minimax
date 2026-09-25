from __future__ import annotations

from uuid import uuid4
import httpx

BASE = "https://cp.compshare.cn/minimax/v2"


class Upstream:
    def __init__(self, key: str, mode: str, mock_points: int):
        self.key, self.mode, self.mock_points = key, mode, mock_points
        self.mock_tasks: dict[str, dict] = {}

    def _request(self, method: str, path: str, json_body: dict | None = None) -> dict:
        if self.mode != "real":
            raise RuntimeError("mock 模式不发送网络请求")
        with httpx.Client(timeout=httpx.Timeout(120, connect=15)) as client:
            response = client.request(method, BASE + path, headers={"Authorization": f"Bearer {self.key}", "Accept": "application/json"}, json=json_body)
            response.raise_for_status()
            return response.json()

    def balance(self) -> dict:
        if self.mode == "mock":
            return {"total_points": self.mock_points, "available_points": self.mock_points, "reserved_points": 0, "mock": True}
        return self._request("GET", "/query/point_usage_summary")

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
