from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import secrets


@dataclass(frozen=True)
class Config:
    database_url: str
    jwt_secret: str
    upstream_key: str
    upstream_mode: str
    mock_points: int
    object_dir: Path
    production: bool
    cors_origins: tuple[str, ...]
    admin_totp_secret: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    wechat_qr: Path | None = None
    alipay_qr: Path | None = None

    @classmethod
    def from_env(cls) -> "Config":
        production = os.getenv("CLOUD_ENV") == "production"
        secret = os.getenv("CLOUD_JWT_SECRET") or ("" if production else secrets.token_urlsafe(48))
        key = os.getenv("CLOUD_UPSTREAM_KEY", "")
        mode = os.getenv("CLOUD_UPSTREAM_MODE", "real" if production else "mock")
        if not secret or len(secret) < 32:
            raise RuntimeError("生产环境必须设置至少 32 字符的 CLOUD_JWT_SECRET")
        if production and (mode != "real" or not key):
            raise RuntimeError("生产环境必须配置真实 CLOUD_UPSTREAM_KEY，禁止 mock")
        totp = os.getenv("CLOUD_ADMIN_TOTP_SECRET", "")
        if production and not totp:
            raise RuntimeError("生产环境必须配置 CLOUD_ADMIN_TOTP_SECRET")
        smtp_host = os.getenv("CLOUD_SMTP_HOST", "")
        smtp_from = os.getenv("CLOUD_SMTP_FROM", "")
        if production and (not smtp_host or not smtp_from):
            raise RuntimeError("生产环境注册需要 CLOUD_SMTP_HOST 与 CLOUD_SMTP_FROM")
        wechat_qr = Path(os.environ["CLOUD_WECHAT_QR"]).resolve() if os.getenv("CLOUD_WECHAT_QR") else None
        alipay_qr = Path(os.environ["CLOUD_ALIPAY_QR"]).resolve() if os.getenv("CLOUD_ALIPAY_QR") else None
        if production and (not wechat_qr or not wechat_qr.is_file() or not alipay_qr or not alipay_qr.is_file()):
            raise RuntimeError("生产环境必须配置有效的微信与支付宝收款二维码")
        root = Path(__file__).resolve().parents[1]
        db = os.getenv("CLOUD_DATABASE_URL", f"sqlite:///{(root / 'data/cloud-service.sqlite3').as_posix()}")
        if production and not db.startswith("postgresql+psycopg://"):
            raise RuntimeError("生产环境必须使用 PostgreSQL")
        object_dir = Path(os.getenv("CLOUD_OBJECT_DIR", str(root / "data/cloud-service-objects"))).resolve()
        origins = tuple(filter(None, os.getenv("CLOUD_CORS_ORIGINS", "tauri://localhost,http://tauri.localhost,https://tauri.localhost").split(",")))
        return cls(db, secret, key, mode, int(os.getenv("CLOUD_MOCK_POINTS", "10000")), object_dir, production, origins, totp,
                   smtp_host, int(os.getenv("CLOUD_SMTP_PORT", "587")), os.getenv("CLOUD_SMTP_USER", ""),
                   os.getenv("CLOUD_SMTP_PASSWORD", ""), smtp_from, wechat_qr, alipay_qr)
