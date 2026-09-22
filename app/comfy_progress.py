"""订阅当前H3任务的真实节点进度，不用计时估算百分比。"""

import json
import threading

from websockets.exceptions import ConnectionClosed


class ProgressObserver:
    def __init__(self, url, callback):
        from websockets.sync.client import connect

        self.callback = callback
        self.prompt_id = None
        self.active = False
        self.stop = threading.Event()
        self.connection = connect(url, open_timeout=15, max_size=16 * 1024 * 1024)
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        while not self.stop.is_set():
            try:
                raw = self.connection.recv(timeout=0.5)
            except TimeoutError:
                continue
            except (ConnectionClosed, OSError):
                break
            if not isinstance(raw, str):
                continue
            try:
                event = json.loads(raw)
                data = event.get("data", {})
                kind = event.get("type")
                if kind == "executing":
                    self.active = data.get("prompt_id") == self.prompt_id
                    if self.active and data.get("node"):
                        self.callback(0, "H3正在处理节点 " + str(data["node"]))
                if kind == "progress" and (
                    data.get("prompt_id") == self.prompt_id
                    and self.prompt_id
                    or self.active
                    and not data.get("prompt_id")
                ):
                    value = float(data["value"])
                    maximum = float(data["max"])
                    if maximum > 0:
                        self.callback(
                            round(100 * value / maximum),
                            "H3当前阶段 " + str(data["value"]) + "/" + str(data["max"]),
                        )
            except (ValueError, KeyError, TypeError):
                continue

    def close(self):
        self.stop.set()
        self.connection.close()
        self.thread.join(timeout=2)
