"""提供支持 HTTP Range 的本地试听服务，允许音频拖动定位。"""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[2]


class PreviewFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        # 避免浏览器继续使用旧临时服务的不支持分段请求的响应。
        response.headers["Cache-Control"] = "no-store"
        return response


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8195)
    args = parser.parse_args()
    files = PreviewFiles(directory=ROOT / "outputs/music-benchmark", html=True)
    app = Starlette(routes=[Mount("/", app=files)])
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
