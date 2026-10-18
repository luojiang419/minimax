from __future__ import annotations

from dataclasses import dataclass, field
import base64
import os
from pathlib import Path
import secrets
from PIL import Image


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
    balance_mode: str = "mock"
    max_recharge_yuan: int = 10000
    account_password_key: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> "Config":
        production = os.getenv("CLOUD_ENV") == "production"
        password_key = os.getenv("CLOUD_ACCOUNT_PASSWORD_KEY", "")
        if production or password_key:
            from cryptography.fernet import Fernet
            try:
                Fernet(password_key.encode())
            except (ValueError, TypeError):
                raise RuntimeError("须配置有效的 CLOUD_ACCOUNT_PASSWORD_KEY 作为新账号密码独立加密密钥") from None
        secret = os.getenv("CLOUD_JWT_SECRET") or ("" if production else secrets.token_urlsafe(48))
        key = os.getenv("CLOUD_UPSTREAM_KEY", "")
        mode = os.getenv("CLOUD_UPSTREAM_MODE", "real" if production else "mock")
        balance_mode = os.getenv("CLOUD_BALANCE_MODE", "real" if mode == "real" else "mock")
        max_recharge_yuan = int(os.getenv("CLOUD_MAX_RECHARGE_YUAN", "10000"))
        if not 1 <= max_recharge_yuan <= 10000:
            raise RuntimeError("CLOUD_MAX_RECHARGE_YUAN 必须在 1 到 10000 元之间")
        if balance_mode not in {"mock", "real"} or (balance_mode == "real" and not key.startswith("sk-ml-")):
            raise RuntimeError("真实积分池模式必须配置有效的 CLOUD_UPSTREAM_KEY")
        if not secret or len(secret) < 32:
            raise RuntimeError("生产环境必须设置至少 32 字符的 CLOUD_JWT_SECRET")
        if production and (mode != "real" or balance_mode != "real" or not key.startswith("sk-ml-") or key.strip() != key):
            raise RuntimeError("生产环境必须配置真实 CLOUD_UPSTREAM_KEY，禁止 mock")
        totp = os.getenv("CLOUD_ADMIN_TOTP_SECRET", "")
        if production and not totp:
            raise RuntimeError("生产环境必须配置 CLOUD_ADMIN_TOTP_SECRET")
        if production:
            try:
                normalized = totp.upper().replace(" ", "")
                decoded = base64.b32decode(normalized + "=" * ((8 - len(normalized) % 8) % 8))
                if len(decoded) < 16:
                    raise ValueError("TOTP secret too short")
            except (ValueError, base64.binascii.Error):
                raise RuntimeError("CLOUD_ADMIN_TOTP_SECRET 必须是至少 16 字节的 Base32 密钥") from None
        smtp_host = os.getenv("CLOUD_SMTP_HOST", "")
        smtp_from = os.getenv("CLOUD_SMTP_FROM", "")
        wechat_qr = Path(os.environ["CLOUD_WECHAT_QR"]).resolve() if os.getenv("CLOUD_WECHAT_QR") else None
        alipay_qr = Path(os.environ["CLOUD_ALIPAY_QR"]).resolve() if os.getenv("CLOUD_ALIPAY_QR") else None
        if production:
            for name, path in (("微信", wechat_qr), ("支付宝", alipay_qr)):
                if not path or not path.is_file():
                    raise RuntimeError(f"生产环境必须配置有效的{name}收款二维码")
                try:
                    with Image.open(path) as image:
                        if image.format != "PNG" or image.width < 200 or image.height < 200:
                            raise ValueError("Invalid payment image")
                        image.verify()
                except (OSError, ValueError):
                    raise RuntimeError(f"生产环境{name}收款码必须是有效 PNG 图片") from None
        root = Path(__file__).resolve().parents[1]
        db = os.getenv("CLOUD_DATABASE_URL", f"sqlite:///{(root / 'data/cloud-service.sqlite3').as_posix()}")
        if production and not db.startswith("postgresql+psycopg://"):
            raise RuntimeError("生产环境必须使用 PostgreSQL")
        object_dir = Path(os.getenv("CLOUD_OBJECT_DIR", str(root / "data/cloud-service-objects"))).resolve()
        origins = tuple(filter(None, os.getenv("CLOUD_CORS_ORIGINS", "tauri://localhost,http://tauri.localhost,https://tauri.localhost").split(",")))
        return cls(db, secret, key, mode, int(os.getenv("CLOUD_MOCK_POINTS", "10000")), object_dir, production, origins, totp,
                   smtp_host, int(os.getenv("CLOUD_SMTP_PORT") or "587"), os.getenv("CLOUD_SMTP_USER", ""),
                   os.getenv("CLOUD_SMTP_PASSWORD", ""), smtp_from, wechat_qr, alipay_qr, balance_mode, max_recharge_yuan, password_key)
