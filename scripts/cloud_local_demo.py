"""Run the cloud API, mock worker, and operator page on localhost for review."""
from __future__ import annotations

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import secrets
import sys
from threading import Event, Thread
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn
from sqlalchemy import select

from cloud_service.app import create_app
from cloud_service.config import Config
from cloud_service.db import User, Wallet
from cloud_service.security import hash_password
from cloud_service.upstream import Upstream
from cloud_service.worker import run_once

DEMO_DIR = ROOT / ".tmp" / "cloud-local-demo"
API_PORT = 8787
WEB_PORT = 8090


class StaticHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "cloud-operator" / "src"), **kwargs)

    def log_message(self, *_args):
        pass


def read_or_create(path: Path, creator):
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    value = creator()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(value, encoding="utf-8")
    os.replace(temporary, path)
    return value


def main():
    logging.basicConfig(level=logging.INFO)
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    jwt_secret = read_or_create(DEMO_DIR / "jwt-secret.txt", lambda: secrets.token_urlsafe(48))
    password = read_or_create(DEMO_DIR / "admin-password.txt", lambda: secrets.token_urlsafe(18))
    config = Config(
        database_url=f"sqlite:///{(DEMO_DIR / 'cloud.db').as_posix()}",
        jwt_secret=jwt_secret,
        upstream_key="",
        upstream_mode="mock",
        mock_points=10000,
        object_dir=DEMO_DIR / "objects",
        production=False,
        cors_origins=(f"http://127.0.0.1:{WEB_PORT}",),
        admin_totp_secret="",
        smtp_host="",
        smtp_port=587,
        smtp_user="",
        smtp_password="",
        smtp_from="",
    )
    upstream = Upstream("", "mock", config.mock_points)
    app = create_app(config, upstream)
    with app.state.sessions() as session:
        admin = session.scalar(select(User).where(User.name == "local-admin"))
        if admin is None:
            user_id = str(uuid4())
            session.add(User(id=user_id, name="local-admin", email="local-admin@example.invalid",
                             password_hash=hash_password(password), role="admin"))
            session.add(Wallet(user_id=user_id, available=0, reserved=0))
            session.commit()

    static = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), StaticHandler)
    Thread(target=static.serve_forever, daemon=True).start()
    stop = Event()

    def worker_loop():
        while not stop.is_set():
            try:
                worked = run_once(app.state.sessions, config.object_dir, upstream)
            except Exception:
                logging.exception("local cloud worker failed")
                worked = False
            stop.wait(2 if worked else 5)

    Thread(target=worker_loop, daemon=True).start()
    (DEMO_DIR / "service.pid").write_text(str(os.getpid()), encoding="ascii")
    logging.info("Local operator page: http://127.0.0.1:%s/", WEB_PORT)
    try:
        uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=API_PORT, log_level="info")).run()
    finally:
        stop.set()
        static.shutdown()
        (DEMO_DIR / "service.pid").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
