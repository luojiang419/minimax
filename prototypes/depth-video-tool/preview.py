"""在浏览器启动正式工作台源码，使用独立的深度工具验收数据。"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATE = ROOT / '.tmp/depth-video-live'


def serve(port: int, state: Path):
    state = state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    os.environ['MINIMAX_JOB_DATABASE_FILE'] = str(state / 'jobs.sqlite3')
    os.environ['MINIMAX_IMAGE_STUDIO_DIR'] = str(state / 'images')
    os.environ['MINIMAX_SERVICE_ENDPOINTS_FILE'] = str(state / 'service-endpoints.json')

    with socket.socket() as listener:
        listener.bind(('127.0.0.1', port))
        active_port = listener.getsockname()[1]
        os.environ['MINIMAX_WEB_PORT'] = str(active_port)
        from app import config

        config.OUTPUT_DIR = state
        config.WEB_OUTPUT_DIR = state / 'web'
        config.WORK_LIBRARY_FILE = state / 'works.json'
        config.RUNTIME_DIR = state / 'runtime'
        config.COMFY_OUTPUT_DIR = state / 'comfy'
        config.LOG_DIR = state / 'logs'

        import uvicorn
        from app.server import app
        from fastapi.responses import FileResponse

        @app.get('/depth-verification/sample.mp4', include_in_schema=False)
        def sample():
            return FileResponse(ROOT / 'prototypes/clone-center/assets/sample.mp4', media_type='video/mp4')

        listener.listen()
        print(f'http://127.0.0.1:{active_port}/', flush=True)
        uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=active_port, log_level='warning')).run(sockets=[listener])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=63077)
    parser.add_argument('--state', type=Path, default=DEFAULT_STATE)
    args = parser.parse_args()
    serve(args.port, args.state)
