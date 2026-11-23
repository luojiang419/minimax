from __future__ import annotations

from datetime import timedelta, timezone
from datetime import date as CalendarDate
from decimal import Decimal
import base64
import binascii
from io import BytesIO
import hashlib
import json
from pathlib import Path
import secrets
from uuid import NAMESPACE_URL, uuid4, uuid5
import asyncio

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from PIL import Image, UnidentifiedImageError
from cryptography.fernet import InvalidToken
from urllib.parse import urlsplit

from .config import Config
from .db import Audit, CloudJob, Message, PasswordReset, PoolGuard, RechargeOrder, Ticket, User, Wallet, WalletEntry, make_session_factory, utcnow
from .security import access_token, decode_access_claims, hash_password, issue_tokens, password_vault, revoke_user_sessions, rotate_refresh, token_digest, verify_password, verify_totp
from .upstream import Upstream

RATES = {"480P": 10, "768P": 20, "1080P": 38, "2K": 40, "4K": 44}
RATIOS = {"21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}
# ¥9.90 体验档由平台定价；其余六档为优云 2026-09-08 文档截图套餐价乘 2。
RECHARGE_PACKAGES = (
    ("starter_500", 500, 990),
    ("points_1100", 1100, 1880),
    ("points_4500", 4500, 7410),
    ("points_12000", 12000, 18810),
    ("points_25000", 25000, 37810),
    ("points_105000", 105000, 151810),
    ("points_238000", 238000, 341810),
)
PACKAGE_POINTS_BY_CENTS = {amount_cents: points for _, points, amount_cents in RECHARGE_PACKAGES}
CUSTOM_RECHARGE_MAX_YUAN = 500
AUTH = HTTPBearer(auto_error=False)


class Registration(BaseModel):
    email: EmailStr
    username: str = Field(min_length=2, max_length=80)
    password: str = Field(min_length=4, max_length=128)


class ResetStart(BaseModel):
    username: str = Field(min_length=2, max_length=80)
    email: EmailStr


class ResetComplete(ResetStart):
    code: str = Field(min_length=6, max_length=6)
    new_password: str = Field(min_length=4, max_length=128)


class Login(BaseModel):
    username: str
    password: str
    totp_code: str | None = None


class Refresh(BaseModel):
    refresh_token: str


class OrderCreate(BaseModel):
    amount_yuan: Decimal = Field(ge=1, le=10000, decimal_places=2)
    method: str


class ConfirmPayment(BaseModel):
    payment_reference: str | None = Field(default=None, min_length=6, max_length=100)


class GiftPoints(BaseModel):
    points: int = Field(strict=True, gt=0, le=2_000_000_000)
    reason: str = Field(min_length=2, max_length=500)


class ManualRecharge(OrderCreate, ConfirmPayment):
    order_id: str | None = Field(default=None, max_length=36)


class AccountAction(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class ResetAccountPassword(AccountAction):
    new_password: str | None = Field(default=None, min_length=4, max_length=128)


class AccountStatus(AccountAction):
    active: bool = Field(strict=True)


class ResolveJob(BaseModel):
    action: str
    evidence: str = Field(min_length=8, max_length=500)
    upstream_id: str | None = None


class ReviewPasswordReset(BaseModel):
    evidence: str = Field(min_length=8, max_length=500)


class JobCreate(BaseModel):
    payload: dict


class TicketCreate(BaseModel):
    subject: str = Field(min_length=2, max_length=120)


class SupportMessageJson(BaseModel):
    text: str = Field(default="", max_length=2000)
    image_data_url: str | None = None


def uid() -> str:
    return str(uuid4())


def recharge_points(amount_cents: int) -> int:
    if amount_cents in PACKAGE_POINTS_BY_CENTS:
        return PACKAGE_POINTS_BY_CENTS[amount_cents]
    if amount_cents % 100 == 0 and amount_cents <= CUSTOM_RECHARGE_MAX_YUAN * 100:
        return amount_cents // 100 * 50
    raise HTTPException(422, "请选择页面列出的套餐，或输入 1–500 元整数金额")


def public_user(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


def public_order(order: RechargeOrder) -> dict:
    return {"id": order.id, "user_id": order.user_id, "amount_yuan": order.amount_cents / 100,
            "amount_cents": order.amount_cents,
            "points": order.points, "method": order.method, "status": order.status,
            "record_no": "RC-" + order.id.replace("-", "").upper(),
            "created_at": order.created_at.isoformat(), "reviewed_at": order.reviewed_at.isoformat() if order.reviewed_at else None}


def admin_order(session: Session, order: RechargeOrder) -> dict:
    owner = session.get(User, order.user_id)
    return {**public_order(order), "user_name": owner.name if owner else "未知用户", "user_email": owner.email if owner else ""}


def public_job(job: CloudJob) -> dict:
    eta_updated = job.eta_updated_at
    if eta_updated and eta_updated.tzinfo is None:
        eta_updated = eta_updated.replace(tzinfo=timezone.utc)
    return {"id": job.id, "status": job.status, "resolution": job.resolution, "ratio": job.ratio,
            "duration": job.duration, "quoted_points": job.quoted_points, "charged_points": job.charged_points,
            "upstream_id": job.upstream_id, "result_url": job.result_url, "error": job.error,
            "estimated_remaining_seconds": 0 if job.status in {"succeeded", "failed", "cancelled"} else job.estimated_remaining_seconds,
            "eta_updated_at": eta_updated.isoformat() if eta_updated else None,
            "created_at": job.created_at.isoformat(), "updated_at": job.updated_at.isoformat()}


def validate_payload(payload: dict) -> int:
    if set(payload) - {"model", "content", "resolution", "ratio", "duration", "use_context_ir", "aigc_watermark"}:
        raise HTTPException(422, "包含未经允许的云端参数")
    if payload.get("model") != "MiniMax-H3":
        raise HTTPException(422, "模型无效")
    resolution, ratio, duration = payload.get("resolution"), payload.get("ratio"), payload.get("duration")
    if resolution not in RATES or ratio not in RATIOS or type(duration) is not int or not 4 <= duration <= 30:
        raise HTTPException(422, "分辨率、画幅或时长无效")
    content = payload.get("content")
    if not isinstance(content, list) or not content or len(content) > 13:
        raise HTTPException(422, "素材列表无效")
    counts = {"reference_image": 0, "reference_video": 0, "reference_audio": 0, "first_frame": 0, "last_frame": 0}
    text_count = 0
    for item in content:
        if not isinstance(item, dict):
            raise HTTPException(422, "素材格式无效")
        kind = item.get("type")
        if kind == "text":
            text_count += 1
            if not isinstance(item.get("text"), str) or len(item["text"].strip()) < 1 or len(item["text"]) > 7000:
                raise HTTPException(422, "提示词无效")
            continue
        role = item.get("role")
        expected = {"image_url": {"reference_image", "first_frame", "last_frame"},
                    "video_url": {"reference_video"}, "audio_url": {"reference_audio"}}
        if role not in expected.get(kind, set()):
            raise HTTPException(422, "素材类型或用途无效")
        url = item.get(kind, {}).get("url") if isinstance(item.get(kind), dict) else None
        if not isinstance(url, str) or not (url.startswith("data:") or url.startswith("https://")):
            raise HTTPException(422, "素材 URL 无效")
        counts[role] += 1
    if text_count != 1 or counts["reference_image"] > 9 or counts["reference_video"] > 3 or counts["reference_audio"] > 3 or counts["first_frame"] > 1 or counts["last_frame"] > 1:
        raise HTTPException(422, "提示词或素材数量无效")
    if len(json.dumps(payload, ensure_ascii=False)) > 72 * 1024 * 1024:
        raise HTTPException(413, "素材请求超过 72 MiB")
    return RATES[resolution] * duration


def wallet_entry(session: Session, user_id: str, kind: str, source_id: str, available: int, reserved: int):
    session.add(WalletEntry(id=uid(), user_id=user_id, kind=kind, source_id=source_id, available_delta=available, reserved_delta=reserved))


def wallet_sum(session: Session, field) -> int:
    # 追回后形成的欠额不能抵消其他用户权益、虚增可分配额度。
    if field is Wallet.available:
        from sqlalchemy import case
        field = case((Wallet.available > 0, Wallet.available), else_=0)
    return int(session.scalar(select(func.coalesce(func.sum(field), 0))) or 0)


def allocatable_points(balance: dict, available: int, reserved: int) -> int:
    # 上游额度仅在生成时实际消耗；已发行的用户积分必须先从可分配额度中扣除。
    return max(0, min(int(balance.get("available_points", 0)) * 2 - available,
                      int(balance.get("total_points", 0)) * 2 - available - reserved))


def require_pool_coverage(session: Session, balance: dict, extra_user_points: int = 0):
    session.execute(select(PoolGuard).where(PoolGuard.id == 1).with_for_update()).scalar_one()
    available_liability = wallet_sum(session, Wallet.available) + extra_user_points
    total_liability = available_liability + wallet_sum(session, Wallet.reserved)
    if int(balance.get("available_points", 0)) * 2 < available_liability or int(balance.get("total_points", 0)) * 2 < total_liability:
        raise HTTPException(409, "上游积分池不足以覆盖用户权益")


def create_app(config: Config | None = None, upstream: Upstream | None = None) -> FastAPI:
    config = config or Config.from_env()
    if config.production and config.object_dir.is_relative_to(Path(__file__).resolve().parents[1]):
        raise RuntimeError("生产素材目录须配置为独立私有存储路径")
    config.object_dir.mkdir(parents=True, exist_ok=True)
    factory = make_session_factory(config.database_url)
    upstream = upstream or Upstream(config.upstream_key, config.upstream_mode, config.mock_points, config.balance_mode)
    app = FastAPI(title="MiniMax Studio Cloud", version="0.1.0")
    from .concurrency import RequestConcurrencyMiddleware
    app.add_middleware(RequestConcurrencyMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=list(config.cors_origins), allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type", "Idempotency-Key"])
    app.state.config, app.state.sessions, app.state.upstream = config, factory, upstream

    def db():
        with factory() as session:
            yield session

    def user(credentials: HTTPAuthorizationCredentials | None = Depends(AUTH), session: Session = Depends(db)) -> User:
        if not credentials:
            raise HTTPException(401, "请先登录")
        try:
            claims = decode_access_claims(credentials.credentials, config.jwt_secret)
            user_id = str(claims["sub"])
        except Exception:
            raise HTTPException(401, "登录已过期") from None
        found = session.get(User, user_id)
        if not found or not found.active:
            raise HTTPException(401, "账号不可用")
        if claims.get("ver", 0) != found.auth_version:
            raise HTTPException(401, "账号信息已更新，请重新登录")
        return found

    def admin(current: User = Depends(user)) -> User:
        if current.role != "admin":
            raise HTTPException(403, "需要管理员权限")
        return current

    def member_account(session: Session, user_id: str, *, lock: bool = False) -> User:
        query = select(User).where(User.id == user_id, User.role == "user")
        member = session.scalar(query.with_for_update() if lock else query)
        if not member:
            raise HTTPException(404, "用户不存在")
        return member

    def managed_member(session: Session, user_id: str, *, lock: bool = False) -> User:
        member = member_account(session, user_id, lock=lock)
        if not member.managed_account:
            raise HTTPException(403, "新增账号管理仅适用于功能上线后注册的用户")
        return member

    def ticket_for(session: Session, ticket_id: str, current: User) -> Ticket:
        ticket = session.get(Ticket, ticket_id)
        if not ticket or (current.role != "admin" and ticket.user_id != current.id):
            raise HTTPException(404, "会话不存在")
        return ticket

    @app.get("/health")
    def health():
        return {"status": "ok", "upstream_mode": config.upstream_mode, "balance_mode": config.balance_mode,
                "payment_ready": bool(config.wechat_qr and config.alipay_qr) or not config.production}

    @app.get("/payment-methods/{method}/qr")
    def payment_qr(method: str):
        path = config.wechat_qr if method == "wechat" else config.alipay_qr if method == "alipay" else None
        if not path or not path.is_file():
            raise HTTPException(404, "收款码尚未配置")
        return FileResponse(path, headers={"Cache-Control": "private, no-store"})

    @app.post("/auth/register")
    def register(body: Registration, session: Session = Depends(db)):
        username = body.username.strip()
        if not username or session.scalar(select(User.id).where((User.name == username) | (User.email == body.email.lower()))):
            raise HTTPException(409, "用户名或邮箱已被使用")
        member = User(id=uid(), email=body.email.lower(), name=username,
                      password_hash=hash_password(body.password), role="user", managed_account=True,
                      password_ciphertext=password_vault(config).encrypt(body.password.encode()).decode())
        session.add(member)
        session.add(Wallet(user_id=member.id, available=0, reserved=0))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(409, "用户名或邮箱已被使用") from None
        return {"user": public_user(member)}

    @app.post("/auth/password-reset/start")
    def reset_start(body: ResetStart, session: Session = Depends(db)):
        generic = {"status": "如果用户名和邮箱匹配，找回申请已提交，请联系管理员核验身份"}
        found = session.scalar(select(User).where(User.name == body.username.strip(), User.email == body.email.lower()))
        if not found or not found.active or found.role != "user":
            return generic
        previous = session.get(PasswordReset, found.id)
        if previous and previous.status == "approved" and previous.expires_at.replace(tzinfo=timezone.utc) > utcnow():
            return generic
        if previous and (utcnow() - previous.sent_at.replace(tzinfo=timezone.utc)).total_seconds() < 60:
            return generic
        reset = previous or PasswordReset(user_id=found.id)
        reset.code_hash = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
        reset.expires_at, reset.sent_at, reset.attempts, reset.status = utcnow() + timedelta(days=1), utcnow(), 0, "pending"
        session.add(reset)
        session.commit()
        return generic

    @app.post("/auth/password-reset/complete")
    def reset_complete(body: ResetComplete, session: Session = Depends(db)):
        found = session.scalar(select(User).where(User.name == body.username.strip(), User.email == body.email.lower()).with_for_update())
        if not found:
            raise HTTPException(400, "账号或验证码无效")
        reset = session.scalar(select(PasswordReset).where(PasswordReset.user_id == found.id).with_for_update())
        digest = hashlib.sha256((config.jwt_secret + found.id + body.code).encode()).hexdigest()
        if not reset or reset.status != "approved" or reset.expires_at.replace(tzinfo=timezone.utc) < utcnow() or reset.attempts >= 5:
            raise HTTPException(400, "验证码无效或已过期")
        if not secrets.compare_digest(reset.code_hash, digest):
            reset.attempts += 1
            session.commit()
            raise HTTPException(400, "验证码无效或已过期")
        found.password_hash = hash_password(body.new_password)
        if found.managed_account:
            found.password_ciphertext = password_vault(config).encrypt(body.new_password.encode()).decode()
        revoke_user_sessions(session, found)
        session.delete(reset)
        session.commit()
        return {"status": "password_reset"}

    @app.get("/admin/password-resets")
    def pending_password_resets(_: User = Depends(admin), session: Session = Depends(db)):
        rows = session.scalars(select(PasswordReset).where(PasswordReset.status == "pending",
            PasswordReset.expires_at > utcnow()).order_by(PasswordReset.sent_at.desc()).limit(100)).all()
        return [{"user_id": row.user_id, "username": session.get(User, row.user_id).name,
                 "email": session.get(User, row.user_id).email, "requested_at": row.sent_at.isoformat()}
                for row in rows]

    @app.post("/admin/password-resets/{user_id}/approve")
    def approve_password_reset(user_id: str, body: ReviewPasswordReset,
                               current: User = Depends(admin), session: Session = Depends(db)):
        reset = session.scalar(select(PasswordReset).where(PasswordReset.user_id == user_id).with_for_update())
        if not reset or reset.status != "pending" or reset.expires_at.replace(tzinfo=timezone.utc) < utcnow():
            raise HTTPException(409, "该找回申请已处理或过期")
        code = f"{secrets.randbelow(1_000_000):06d}"
        reset.code_hash = hashlib.sha256((config.jwt_secret + user_id + code).encode()).hexdigest()
        reset.status, reset.expires_at, reset.attempts = "approved", utcnow() + timedelta(minutes=10), 0
        session.add(Audit(id=uid(), admin_id=current.id, action="approve_password_reset", target_id=user_id,
                          detail={"evidence": body.evidence.strip()}))
        session.commit()
        return {"user_id": user_id, "code": code, "expires_at": reset.expires_at.isoformat()}

    @app.post("/admin/password-resets/{user_id}/reject")
    def reject_password_reset(user_id: str, body: ReviewPasswordReset,
                              current: User = Depends(admin), session: Session = Depends(db)):
        reset = session.scalar(select(PasswordReset).where(PasswordReset.user_id == user_id).with_for_update())
        if not reset or reset.status != "pending":
            raise HTTPException(409, "该找回申请已处理")
        session.delete(reset)
        session.add(Audit(id=uid(), admin_id=current.id, action="reject_password_reset", target_id=user_id,
                          detail={"evidence": body.evidence.strip()}))
        session.commit()
        return {"user_id": user_id, "status": "rejected"}

    @app.post("/auth/login")
    def login(body: Login, session: Session = Depends(db)):
        found = session.scalar(select(User).where(User.name == body.username.strip()).with_for_update())
        if not found or not found.active:
            raise HTTPException(401, "用户名或密码错误")
        if not verify_password(body.password, found.password_hash):
            raise HTTPException(401, "用户名或密码错误")
        if found.role == "admin" and config.admin_totp_secret and not verify_totp(config.admin_totp_secret, body.totp_code or ""):
            raise HTTPException(401, "管理员动态验证码错误")
        tokens = issue_tokens(session, found, config.jwt_secret)
        session.commit()
        return {**tokens, "user": public_user(found)}

    @app.post("/auth/refresh")
    def refresh(body: Refresh, session: Session = Depends(db)):
        tokens = rotate_refresh(session, body.refresh_token, config.jwt_secret)
        if not tokens:
            raise HTTPException(401, "登录已过期")
        session.commit()
        return tokens

    @app.post("/auth/logout")
    def logout(body: Refresh, current: User = Depends(user), session: Session = Depends(db)):
        from .db import SessionToken
        row = session.scalar(select(SessionToken).where(SessionToken.token_hash == token_digest(body.refresh_token), SessionToken.user_id == current.id))
        if row:
            row.revoked = True
            session.commit()
        return {"ok": True}

    from .operator_session import install_operator_sessions
    install_operator_sessions(app, db, login, Login, config.jwt_secret)

    @app.get("/me")
    def me(current: User = Depends(user)):
        return public_user(current)

    @app.get("/pricing")
    def pricing():
        packages = [{"code": code, "points": points, "amount_yuan": cents / 100, "amount_cents": cents}
                    for code, points, cents in RECHARGE_PACKAGES if cents <= config.max_recharge_yuan * 100]
        return {"version": 2, "points_per_yuan": 50, "max_recharge_yuan": config.max_recharge_yuan,
                "max_custom_recharge_yuan": min(config.max_recharge_yuan, CUSTOM_RECHARGE_MAX_YUAN),
                "recharge_packages": packages,
                "rates_per_second": RATES, "durations": [4, 30], "ratios": sorted(RATIOS)}

    @app.get("/wallet")
    def get_wallet(current: User = Depends(user), session: Session = Depends(db)):
        wallet = session.get(Wallet, current.id)
        return {"available": wallet.available, "reserved": wallet.reserved}

    @app.get("/wallet/entries")
    def wallet_entries(kind: str | None = Query(default=None, max_length=40), current: User = Depends(user), session: Session = Depends(db)):
        query = select(WalletEntry).where(WalletEntry.user_id == current.id)
        if kind is not None:
            query = query.where(WalletEntry.kind == kind)
        entries = session.scalars(query.order_by(WalletEntry.created_at.desc(), WalletEntry.id).limit(100)).all()
        return [{"kind": x.kind, "source_id": x.source_id, "available_delta": x.available_delta,
                 "reserved_delta": x.reserved_delta, "created_at": x.created_at.isoformat()} for x in entries]

    @app.post("/recharge-orders")
    def create_order(body: OrderCreate, idempotency_key: str = Header(..., min_length=8, max_length=100), current: User = Depends(user), session: Session = Depends(db)):
        if body.method not in {"wechat", "alipay"}:
            raise HTTPException(422, "收款方式无效")
        amount_cents = int(body.amount_yuan * 100)
        # 所有发分和收回共用池锁，防止跨请求重复预分配或超发。
        try:
            balance = upstream.balance(fresh=True)
        except Exception:
            balance = None
        session.execute(select(PoolGuard).where(PoolGuard.id == 1).with_for_update()).scalar_one()
        existing = session.scalar(select(RechargeOrder).where(RechargeOrder.user_id == current.id, RechargeOrder.request_key == idempotency_key))
        if existing:
            if existing.amount_cents != amount_cents or existing.method != body.method:
                raise HTTPException(409, "同一请求编号对应的充值金额或方式不一致")
            return public_order(existing)
        if amount_cents > config.max_recharge_yuan * 100:
            raise HTTPException(422, f"当前单笔充值上限为 {config.max_recharge_yuan} 元")
        points = recharge_points(amount_cents)
        if balance is None:
            raise HTTPException(503, "暂时无法查询积分池，请稍后重试本次充值申报")
        outstanding = session.scalar(select(RechargeOrder.id).where(
            RechargeOrder.user_id == current.id, RechargeOrder.status == "preallocated"))
        if outstanding:
            raise HTTPException(409, "已有一笔预分配充值待核对，请先等待管理员处理，勿重复申报")
        require_pool_coverage(session, balance, points)
        wallet = session.scalar(select(Wallet).where(Wallet.user_id == current.id).with_for_update())
        if wallet.available < 0:
            raise HTTPException(409, "账号存在已收回积分欠额，请联系管理员核实收款后充值")
        if wallet.available + points > 2_147_483_647:
            raise HTTPException(409, "充值后余额超过上限")
        order_id = uid()
        order = RechargeOrder(id=order_id, user_id=current.id, request_key=idempotency_key, amount_cents=amount_cents,
                              points=points, method=body.method, status="preallocated",
                              payment_reference="RC-" + order_id.replace("-", "").upper())
        wallet.available += points
        wallet_entry(session, current.id, "recharge_provisional", order.id, points, 0)
        session.add(order)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = session.scalar(select(RechargeOrder).where(RechargeOrder.user_id == current.id, RechargeOrder.request_key == idempotency_key))
            if not existing or existing.amount_cents != amount_cents or existing.method != body.method:
                raise HTTPException(409, "同一请求编号对应的充值数据不一致") from None
            return public_order(existing)
        return public_order(order)

    @app.get("/recharge-orders")
    def list_orders(current: User = Depends(user), session: Session = Depends(db)):
        return [public_order(x) for x in session.scalars(select(RechargeOrder).where(RechargeOrder.user_id == current.id).order_by(RechargeOrder.created_at.desc()).limit(100))]

    @app.post("/recharge-orders/{order_id}/recheck")
    def recheck_order(order_id: str, current: User = Depends(user), session: Session = Depends(db)):
        order = session.scalar(select(RechargeOrder).where(RechargeOrder.id == order_id, RechargeOrder.user_id == current.id).with_for_update())
        if not order:
            raise HTTPException(404, "订单不存在")
        if order.status == "unpaid":
            order.status = "pending_review"
            session.commit()
        return public_order(order)

    @app.get("/admin/overview")
    def admin_overview(_: User = Depends(admin), session: Session = Depends(db)):
        balance = upstream.balance()
        available, reserved = wallet_sum(session, Wallet.available), wallet_sum(session, Wallet.reserved)
        pending = session.scalars(select(RechargeOrder).where(RechargeOrder.status.in_(["pending_review", "preallocated"])).order_by(RechargeOrder.created_at.desc()).limit(50)).all()
        return {"pending_orders": [admin_order(session, x) for x in pending], "upstream": balance,
                "wallet_available": available, "wallet_reserved": reserved,
                "allocatable_user_points": allocatable_points(balance, available, reserved),
                "open_tickets": session.scalar(select(func.count()).select_from(Ticket).where(Ticket.status == "open")),
                "message_count": session.scalar(select(func.count()).select_from(Message))}

    @app.get("/admin/revenue")
    def admin_revenue(response: Response, start_date: CalendarDate | None = None, end_date: CalendarDate | None = None,
                      offset: int = Query(default=0, ge=0), limit: int = Query(default=4, ge=1, le=50),
                      q: str = Query(default='', max_length=100), _: User = Depends(admin), session: Session = Depends(db)):
        from .revenue import report
        response.headers['Cache-Control'] = 'no-store'
        try:
            return report(session, upstream, start_date, end_date, offset, limit, q)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/admin/users")
    def admin_users(q: str = Query(default="", max_length=100), offset: int = Query(default=0, ge=0),
                    limit: int = Query(default=4, ge=1, le=100), _: User = Depends(admin), session: Session = Depends(db)):
        filters = [User.role == "user"]
        if q.strip():
            pattern = "%" + q.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            filters.append(User.name.ilike(pattern, escape="!") | User.email.ilike(pattern, escape="!"))
        total = session.scalar(select(func.count()).select_from(User).where(*filters))
        rows = session.execute(select(User, Wallet).join(Wallet, Wallet.user_id == User.id).where(*filters)
                               .order_by(User.created_at.desc(), User.id).offset(offset).limit(limit)).all()
        generated_counts = dict(session.execute(
            select(CloudJob.user_id, func.count()).where(
                CloudJob.user_id.in_([member.id for member, _wallet in rows]), CloudJob.status == "succeeded"
            ).group_by(CloudJob.user_id)).all()) if rows else {}
        return {"total": total, "items": [{**public_user(member), "active": member.active,
                 "managed_account": member.managed_account, "password_available": bool(member.managed_account and member.password_ciphertext),
                 "created_at": member.created_at.isoformat(), "available": wallet.available, "reserved": wallet.reserved,
                 "generated_count": generated_counts.get(member.id, 0)}
                 for member, wallet in rows]}

    @app.post("/admin/users/{user_id}/credentials")
    def view_credentials(user_id: str, body: AccountAction, response: Response, current: User = Depends(admin), session: Session = Depends(db)):
        member = managed_member(session, user_id, lock=True)
        if len(body.reason.strip()) < 2:
            raise HTTPException(422, "请填写查看原因")
        if not member.password_ciphertext:
            raise HTTPException(409, "没有可查看的密码记录，请按需重置密码")
        try:
            password = password_vault(config).decrypt(member.password_ciphertext.encode()).decode()
        except (InvalidToken, UnicodeError):
            raise HTTPException(409, "密码记录不可读取，请按需重置密码") from None
        session.add(Audit(id=uid(), admin_id=current.id, action="view_user_credentials", target_id=user_id,
                          detail={"reason": body.reason.strip()}))
        session.commit()
        response.headers["Cache-Control"] = "no-store"
        return {"user_id": member.id, "username": member.name, "email": member.email, "password": password}

    @app.post("/admin/users/{user_id}/reset-password")
    def reset_account_password(user_id: str, body: ResetAccountPassword, response: Response, current: User = Depends(admin), session: Session = Depends(db)):
        member = managed_member(session, user_id, lock=True)
        if len(body.reason.strip()) < 2:
            raise HTTPException(422, "请填写重置原因")
        password = body.new_password if body.new_password is not None else secrets.token_urlsafe(12)
        member.password_hash = hash_password(password)
        member.password_ciphertext = password_vault(config).encrypt(password.encode()).decode()
        revoke_user_sessions(session, member)
        reset = session.get(PasswordReset, member.id)
        if reset:
            session.delete(reset)
        session.add(Audit(id=uid(), admin_id=current.id, action="reset_user_password", target_id=user_id,
                          detail={"reason": body.reason.strip()}))
        session.commit()
        response.headers["Cache-Control"] = "no-store"
        return {"user_id": member.id, "username": member.name, "password": password}

    @app.post("/admin/users/{user_id}/status")
    def update_account_status(user_id: str, body: AccountStatus, current: User = Depends(admin), session: Session = Depends(db)):
        member = managed_member(session, user_id, lock=True)
        if len(body.reason.strip()) < 2:
            raise HTTPException(422, "请填写操作原因")
        if member.active != body.active:
            member.active = body.active
            revoke_user_sessions(session, member)
            session.add(Audit(id=uid(), admin_id=current.id, action="enable_user" if body.active else "disable_user",
                              target_id=user_id, detail={"reason": body.reason.strip()}))
            session.commit()
        return {"user_id": member.id, "active": member.active}

    @app.get("/admin/users/{user_id}/jobs")
    def admin_user_jobs(user_id: str, offset: int = Query(default=0, ge=0), limit: int = Query(default=4, ge=1, le=50),
                        status: str | None = Query(default=None, max_length=24), _: User = Depends(admin), session: Session = Depends(db)):
        member_account(session, user_id)
        filters = [CloudJob.user_id == user_id]
        if status:
            filters.append(CloudJob.status == status)
        total = session.scalar(select(func.count()).select_from(CloudJob).where(*filters))
        jobs = session.scalars(select(CloudJob).where(*filters).order_by(CloudJob.created_at.desc(), CloudJob.id).offset(offset).limit(limit))
        return {"total": total, "items": [public_job(job) for job in jobs]}

    @app.post("/admin/users/{user_id}/jobs/{job_id}/playback")
    def review_user_video(user_id: str, job_id: str, response: Response, current: User = Depends(admin), session: Session = Depends(db)):
        member_account(session, user_id)
        job = session.scalar(select(CloudJob).where(CloudJob.id == job_id, CloudJob.user_id == user_id))
        if not job:
            raise HTTPException(404, "任务不存在")
        if job.status != "succeeded":
            raise HTTPException(409, "该任务尚无可播放视频")
        url, refreshed = job.result_url, False
        if job.upstream_id:
            try:
                result = upstream.task(job.upstream_id)
                task = result.get("task", result)
                fresh_url = task.get("content", {}).get("url")
                if task.get("status") == "succeeded" and isinstance(fresh_url, str) and fresh_url.startswith("https://"):
                    url, refreshed = fresh_url, True
            except Exception:
                pass
        try:
            parsed = urlsplit(url or "")
        except ValueError:
            raise HTTPException(409, "当前没有可用的播放地址，请稍后重试") from None
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise HTTPException(409, "当前没有可用的播放地址，请稍后重试")
        session.add(Audit(id=uid(), admin_id=current.id, action="review_user_video", target_id=job_id, detail={"user_id": user_id}))
        session.commit()
        response.headers["Cache-Control"] = "no-store"
        return {"job": public_job(job), "url": url, "refreshed": refreshed}

    @app.get("/admin/users/{user_id}/wallet-entries")
    def admin_wallet_entries(user_id: str, _: User = Depends(admin), session: Session = Depends(db)):
        member = session.get(User, user_id)
        if not member or member.role != "user":
            raise HTTPException(404, "用户不存在")
        rows = session.execute(select(WalletEntry, Audit, User.name).outerjoin(Audit,
                               (Audit.id == WalletEntry.source_id) | ((Audit.target_id == WalletEntry.source_id)
                               & Audit.action.in_(["confirm_recharge", "manual_recharge"])))
                               .outerjoin(User, User.id == Audit.admin_id).where(WalletEntry.user_id == user_id)
                               .order_by(WalletEntry.created_at.desc(), WalletEntry.id).limit(100)).all()
        return [{"kind": entry.kind, "source_id": entry.source_id, "available_delta": entry.available_delta,
                 "reserved_delta": entry.reserved_delta, "created_at": entry.created_at.isoformat(),
                 "reason": audit.detail.get("reason", "") if audit else "", "operator_name": name or ""}
                for entry, audit, name in rows]

    @app.post("/admin/users/{user_id}/gift-points")
    def gift_points(user_id: str, body: GiftPoints, idempotency_key: str = Header(..., min_length=8, max_length=100),
                    current: User = Depends(admin), session: Session = Depends(db)):
        reason = body.reason.strip()
        if len(reason) < 2:
            raise HTTPException(422, "请填写至少 2 字的赠送原因")
        # 与充值及任务提交共用池锁；重试查询必须放在锁之后，避免并发重复发行。
        session.execute(select(PoolGuard).where(PoolGuard.id == 1).with_for_update()).scalar_one()
        grant_id = str(uuid5(NAMESPACE_URL, f"minimax:gift:{current.id}:{idempotency_key}"))
        existing = session.get(Audit, grant_id)
        if existing:
            if existing.target_id != user_id or existing.detail != {"points": body.points, "reason": reason}:
                raise HTTPException(409, "同一请求编号对应的赠送用户、积分或原因不一致")
            return {"id": grant_id, "user_id": user_id, **existing.detail}
        member = session.get(User, user_id)
        if not member or member.role != "user":
            raise HTTPException(404, "用户不存在")
        if not member.active:
            raise HTTPException(409, "账号不可用，不能赠送积分")
        try:
            balance = upstream.balance(fresh=True)
        except Exception:
            raise HTTPException(503, "暂时无法查询积分池，未赠送积分，请稍后重试") from None
        require_pool_coverage(session, balance, body.points)
        wallet = session.scalar(select(Wallet).where(Wallet.user_id == user_id).with_for_update())
        if wallet.available + body.points > 2_147_483_647:
            raise HTTPException(409, "赠送后余额超过上限")
        wallet.available += body.points
        wallet_entry(session, user_id, "gift", grant_id, body.points, 0)
        session.add(Audit(id=grant_id, admin_id=current.id, action="gift_points", target_id=user_id,
                          detail={"points": body.points, "reason": reason}))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(409, "赠送请求已处理，请用同一请求编号重试") from None
        return {"id": grant_id, "user_id": user_id, "points": body.points, "reason": reason}

    @app.post("/admin/users/{user_id}/recharge")
    def manual_recharge(user_id: str, body: ManualRecharge, idempotency_key: str = Header(..., min_length=8, max_length=100),
                        current: User = Depends(admin), session: Session = Depends(db)):
        request_id = str(uuid5(NAMESPACE_URL, f"minimax:manual-recharge:{current.id}:{idempotency_key}"))
        reference = body.payment_reference.strip() if body.payment_reference else "RC-" + request_id.replace("-", "").upper()
        if body.method not in {"wechat", "alipay"} or len(reference) < 6:
            raise HTTPException(422, "请填写有效付款方式和记账编号")
        amount_cents = int(body.amount_yuan * 100)
        if amount_cents > config.max_recharge_yuan * 100:
            raise HTTPException(422, f"当前单笔充值上限为 {config.max_recharge_yuan} 元")
        points = recharge_points(amount_cents)
        session.execute(select(PoolGuard).where(PoolGuard.id == 1).with_for_update()).scalar_one()
        request_id = str(uuid5(NAMESPACE_URL, f"minimax:manual-recharge:{current.id}:{idempotency_key}"))
        detail = {"user_id": user_id, "amount_cents": amount_cents, "points": points, "method": body.method,
                  "payment_reference": reference, "order_id": body.order_id, "reason": "人工核实收款补录"}
        previous = session.get(Audit, request_id)
        if previous:
            if previous.detail != detail:
                raise HTTPException(409, "同一请求编号对应的人工充值数据不一致")
            return public_order(session.get(RechargeOrder, previous.target_id))
        member = session.get(User, user_id)
        if not member or member.role != "user":
            raise HTTPException(404, "用户不存在")
        if not member.active:
            raise HTTPException(409, "账号不可用，不能充值")
        paid = session.scalar(select(RechargeOrder).where(RechargeOrder.payment_reference == reference))
        if paid:
            if (paid.user_id, paid.amount_cents, paid.method, paid.status) != (user_id, amount_cents, body.method, "confirmed") or (body.order_id and body.order_id != paid.id):
                raise HTTPException(409, "交易流水号已用于其他充值，不能重复入账")
            return public_order(paid)
        if body.order_id:
            order = session.scalar(select(RechargeOrder).where(RechargeOrder.id == body.order_id).with_for_update())
            if not order or (order.user_id, order.amount_cents, order.method) != (user_id, amount_cents, body.method):
                raise HTTPException(409, "所选订单与用户、金额或付款方式不一致")
            if order.status not in {"pending_review", "preallocated", "unpaid"}:
                raise HTTPException(409, "所选订单已处理")
        else:
            matches = session.scalars(select(RechargeOrder).where(RechargeOrder.user_id == user_id,
                RechargeOrder.amount_cents == amount_cents, RechargeOrder.method == body.method,
                RechargeOrder.status.in_(["pending_review", "preallocated", "unpaid"])).with_for_update()).all()
            if len(matches) > 1:
                raise HTTPException(409, "存在多笔同金额待处理订单，请选择对应订单后补录")
            order = matches[0] if matches else None
        credit = 0 if order is not None and order.status == "preallocated" else points
        if credit:
            try:
                balance = upstream.balance(fresh=True)
            except Exception:
                raise HTTPException(503, "暂时无法查询积分池，未充值，请稍后重试") from None
            require_pool_coverage(session, balance, credit)
        wallet = session.scalar(select(Wallet).where(Wallet.user_id == user_id).with_for_update())
        if wallet.available + credit > 2_147_483_647:
            raise HTTPException(409, "充值后余额超过上限")
        if order is None:
            order = RechargeOrder(id=uid(), user_id=user_id, request_key=f"manual:{request_id}",
                                  amount_cents=amount_cents, points=points, method=body.method)
            session.add(order)
        order.status, order.payment_reference, order.reviewed_by, order.reviewed_at = "confirmed", reference, current.id, utcnow()
        wallet.available += credit
        wallet_entry(session, user_id, "recharge", order.id, credit, 0)
        session.add(Audit(id=request_id, admin_id=current.id, action="manual_recharge", target_id=order.id, detail=detail))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(409, "交易流水号或人工充值请求已处理，请核对记录") from None
        return public_order(order)

    @app.get("/admin/recharge-orders")
    def admin_orders(_: User = Depends(admin), session: Session = Depends(db)):
        return [admin_order(session, x) for x in session.scalars(select(RechargeOrder).order_by(RechargeOrder.created_at.desc()).limit(200))]

    @app.get("/admin/jobs/needs-review")
    def review_jobs(_: User = Depends(admin), session: Session = Depends(db)):
        rows = session.scalars(select(CloudJob).where(CloudJob.status == "needs_review").order_by(CloudJob.created_at.desc()).limit(100)).all()
        return [{**public_job(job), "user_name": session.get(User, job.user_id).name} for job in rows]

    @app.post("/admin/jobs/{job_id}/resolve")
    def resolve_job(job_id: str, body: ResolveJob, current: User = Depends(admin), session: Session = Depends(db)):
        if body.action not in {"link", "release"}:
            raise HTTPException(422, "处理方式无效")
        job = session.scalar(select(CloudJob).where(CloudJob.id == job_id).with_for_update())
        if not job:
            raise HTTPException(404, "任务不存在")
        if job.status != "needs_review":
            raise HTTPException(409, "该任务不在待核对状态")
        if body.action == "link":
            if not body.upstream_id or len(body.upstream_id) > 128:
                raise HTTPException(422, "请填写上游任务 ID")
            try:
                task = upstream.task(body.upstream_id).get("task", {})
            except Exception:
                raise HTTPException(409, "无法核实该上游任务 ID") from None
            if task.get("id") != body.upstream_id:
                raise HTTPException(409, "上游任务 ID 不匹配")
            job.upstream_id, job.status, job.error = body.upstream_id, "running", None
        else:
            if job.upstream_id:
                try:
                    status = upstream.task(job.upstream_id).get("task", {}).get("status")
                except Exception:
                    raise HTTPException(409, "当前无法确认上游任务状态，不可释放积分") from None
                if status not in {"failed", "cancelled"}:
                    raise HTTPException(409, "上游任务尚未确认失败或取消，不可释放积分")
            wallet = session.scalar(select(Wallet).where(Wallet.user_id == job.user_id).with_for_update())
            if wallet.reserved < job.quoted_points:
                raise HTTPException(409, "钱包预占余额异常")
            wallet.available += job.quoted_points
            wallet.reserved -= job.quoted_points
            wallet_entry(session, job.user_id, "release", job.id, job.quoted_points, -job.quoted_points)
            job.status, job.charged_points = "failed", 0
            job.error = "人工核对后释放积分"
        session.add(Audit(id=uid(), admin_id=current.id, action=f"resolve_job_{body.action}", target_id=job.id,
                          detail={"evidence": body.evidence, "upstream_id": body.upstream_id}))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(409, "任务已由其他操作处理") from None
        return public_job(job)

    @app.post("/admin/recharge-orders/{order_id}/confirm")
    def confirm_order(order_id: str, body: ConfirmPayment = ConfirmPayment(), current: User = Depends(admin), session: Session = Depends(db)):
        session.execute(select(PoolGuard).where(PoolGuard.id == 1).with_for_update()).scalar_one()
        order = session.scalar(select(RechargeOrder).where(RechargeOrder.id == order_id).with_for_update())
        if not order:
            raise HTTPException(404, "订单不存在")
        reference = body.payment_reference.strip() if body.payment_reference else order.payment_reference or "RC-" + order.id.replace("-", "").upper()
        if len(reference) < 6:
            raise HTTPException(422, "记账编号至少需要 6 位")
        if order.status == "confirmed":
            if order.payment_reference != reference:
                raise HTTPException(409, "订单已用另一付款流水号确认")
            return public_order(order)
        if order.status not in {"pending_review", "preallocated"}:
            raise HTTPException(409, "订单尚未重新提交核对")
        credit = 0 if order.status == "preallocated" else order.points
        if credit:
            try:
                balance = upstream.balance(fresh=True)
            except Exception:
                raise HTTPException(503, "暂时无法查询积分池，请稍后重试") from None
            require_pool_coverage(session, balance, credit)
        wallet = session.scalar(select(Wallet).where(Wallet.user_id == order.user_id).with_for_update())
        if wallet.available + credit > 2_147_483_647:
            raise HTTPException(409, "充值后余额超过上限")
        order.status, order.payment_reference, order.reviewed_by, order.reviewed_at = "confirmed", reference, current.id, utcnow()
        wallet.available += credit
        wallet_entry(session, order.user_id, "recharge", order.id, credit, 0)
        session.add(Audit(id=uid(), admin_id=current.id, action="confirm_recharge", target_id=order.id,
                          detail={"amount_cents": order.amount_cents, "points": order.points, "credited_points": credit,
                                  "payment_reference": order.payment_reference}))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(409, "付款流水号已使用或订单已处理") from None
        return public_order(order)

    @app.post("/admin/recharge-orders/{order_id}/mark-unpaid")
    def mark_unpaid(order_id: str, current: User = Depends(admin), session: Session = Depends(db)):
        session.execute(select(PoolGuard).where(PoolGuard.id == 1).with_for_update()).scalar_one()
        order = session.scalar(select(RechargeOrder).where(RechargeOrder.id == order_id).with_for_update())
        if not order:
            raise HTTPException(404, "订单不存在")
        if order.status == "confirmed":
            raise HTTPException(409, "订单已确认实收，不能作为未付款收回")
        if order.status in {"pending_review", "preallocated"}:
            reclaimed = order.points if order.status == "preallocated" else 0
            if reclaimed:
                wallet = session.scalar(select(Wallet).where(Wallet.user_id == order.user_id).with_for_update())
                # 已消费部分保留负余额，不能误动其他订单预占；后续入账优先抵扣欠额。
                wallet.available -= reclaimed
                wallet_entry(session, order.user_id, "recharge_revoke", order.id, -reclaimed, 0)
            order.status, order.reviewed_by, order.reviewed_at = "unpaid", current.id, utcnow()
            session.add(Audit(id=uid(), admin_id=current.id, action="mark_unpaid", target_id=order.id,
                              detail={"reclaimed_points": reclaimed}))
            session.commit()
        return public_order(order)

    @app.post("/jobs/quote")
    def quote(body: JobCreate, current: User = Depends(user)):
        cost = validate_payload(body.payload)
        return {"pricing_version": 1, "points": cost, "rate_per_second": RATES[body.payload["resolution"]]}

    @app.post("/jobs")
    def create_job(body: JobCreate, idempotency_key: str = Header(..., min_length=8, max_length=100), current: User = Depends(user), session: Session = Depends(db)):
        cost = validate_payload(body.payload)
        existing = session.scalar(select(CloudJob).where(CloudJob.user_id == current.id, CloudJob.request_key == idempotency_key))
        if existing:
            try:
                previous = json.loads((config.object_dir / existing.payload_ref).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise HTTPException(409, "既有任务素材快照无法读取") from None
            if previous != body.payload:
                raise HTTPException(409, "同一请求编号对应的生成参数不一致")
            return public_job(existing)
        balance = upstream.balance(fresh=True)
        require_pool_coverage(session, balance)
        wallet = session.scalar(select(Wallet).where(Wallet.user_id == current.id).with_for_update())
        if wallet.available < cost:
            raise HTTPException(409, "积分不足")
        job_id = uid()
        ref = f"payload-{job_id}.json"
        path = config.object_dir / ref
        path.write_text(json.dumps(body.payload, ensure_ascii=False), encoding="utf-8")
        job = CloudJob(id=job_id, user_id=current.id, request_key=idempotency_key, payload_ref=ref,
                       resolution=body.payload["resolution"], ratio=body.payload["ratio"], duration=body.payload["duration"],
                       quoted_points=cost, status="queued")
        wallet.available -= cost
        wallet.reserved += cost
        wallet_entry(session, current.id, "reserve", job_id, -cost, cost)
        session.add(job)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            path.unlink(missing_ok=True)
            existing = session.scalar(select(CloudJob).where(CloudJob.user_id == current.id, CloudJob.request_key == idempotency_key))
            if existing:
                try:
                    previous = json.loads((config.object_dir / existing.payload_ref).read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    raise HTTPException(409, "既有任务素材快照无法读取") from None
                if previous != body.payload:
                    raise HTTPException(409, "同一请求编号对应的生成参数不一致")
                return public_job(existing)
            raise HTTPException(409, "任务提交冲突") from None
        return public_job(job)

    @app.get("/jobs")
    def list_jobs(current: User = Depends(user), session: Session = Depends(db)):
        return [public_job(x) for x in session.scalars(select(CloudJob).where(CloudJob.user_id == current.id).order_by(CloudJob.created_at.desc()).limit(100))]

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str, current: User = Depends(user), session: Session = Depends(db)):
        job = session.get(CloudJob, job_id)
        if not job or (current.role != "admin" and job.user_id != current.id):
            raise HTTPException(404, "任务不存在")
        result = public_job(job)
        if job.status == "succeeded" and job.upstream_id:
            try:
                response = upstream.task(job.upstream_id)
                task = response.get("task", response)
                url = task.get("content", {}).get("url")
                if task.get("status") == "succeeded" and isinstance(url, str) and url.startswith("https://"):
                    result["result_url"] = url
            except Exception:
                pass  # Keep the last known result URL when the upstream query is temporarily unavailable.
        return result

    @app.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, current: User = Depends(user), session: Session = Depends(db)):
        job = session.scalar(select(CloudJob).where(CloudJob.id == job_id, CloudJob.user_id == current.id).with_for_update())
        if not job:
            raise HTTPException(404, "任务不存在")
        if job.status == "queued":
            wallet = session.scalar(select(Wallet).where(Wallet.user_id == current.id).with_for_update())
            wallet.available += job.quoted_points
            wallet.reserved -= job.quoted_points
            wallet_entry(session, current.id, "release", job.id, job.quoted_points, -job.quoted_points)
            job.status = "cancelled"
            session.commit()
        elif job.status in {"running", "submitting"}:
            job.status = "cancel_requested"
            session.commit()
        return public_job(job)

    @app.post("/support/tickets")
    def create_ticket(body: TicketCreate, current: User = Depends(user), session: Session = Depends(db)):
        ticket = Ticket(id=uid(), user_id=current.id, subject=body.subject.strip(), status="open")
        session.add(ticket)
        session.commit()
        return {"id": ticket.id, "subject": ticket.subject, "status": ticket.status}

    @app.get("/support/tickets")
    def list_tickets(current: User = Depends(user), session: Session = Depends(db)):
        query = select(Ticket) if current.role == "admin" else select(Ticket).where(Ticket.user_id == current.id)
        rows = session.scalars(query.order_by(Ticket.created_at.desc()).limit(100)).all()
        return [{"id": x.id, "user_id": x.user_id, "user_name": session.get(User, x.user_id).name if current.role == "admin" else current.name,
                 "subject": x.subject, "status": x.status, "created_at": x.created_at.isoformat()} for x in rows]

    @app.get("/support/tickets/{ticket_id}/messages")
    def list_messages(ticket_id: str, current: User = Depends(user), session: Session = Depends(db)):
        ticket_for(session, ticket_id, current)
        return [{"id": x.id, "sender_id": x.sender_id, "text": x.text, "has_image": bool(x.image_ref),
                 "created_at": x.created_at.isoformat()} for x in session.scalars(select(Message).where(Message.ticket_id == ticket_id).order_by(Message.created_at).limit(200))]

    @app.post("/support/tickets/{ticket_id}/messages")
    async def send_message(ticket_id: str, text: str = Form(""), image: UploadFile | None = File(None),
                           current: User = Depends(user), session: Session = Depends(db)):
        data = await image.read(5 * 1024 * 1024 + 1) if image else None
        return persist_support_message(ticket_id, text, data, image.content_type if image else None, current, session)

    def persist_support_message(ticket_id: str, text: str, data: bytes | None, mime: str | None,
                                current: User, session: Session):
        ticket = ticket_for(session, ticket_id, current)
        if ticket.status != "open":
            raise HTTPException(409, "会话已关闭")
        text = text.strip()
        if len(text) > 2000 or (not text and not data):
            raise HTTPException(422, "消息内容无效")
        ref = None
        if data:
            if mime not in {"image/png", "image/jpeg", "image/webp"}:
                raise HTTPException(415, "仅支持 PNG、JPEG、WebP")
            if len(data) > 5 * 1024 * 1024:
                raise HTTPException(413, "图片超过 5 MiB")
            try:
                with Image.open(BytesIO(data)) as im:
                    im.verify()
            except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
                raise HTTPException(422, "图片文件无效") from None
            extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
            ref = f"support-{uid()}.{extension}"
            (config.object_dir / ref).write_bytes(data)
        msg = Message(id=uid(), ticket_id=ticket_id, sender_id=current.id, text=text, image_ref=ref)
        session.add(msg)
        session.commit()
        return {"id": msg.id, "text": msg.text, "has_image": bool(ref), "created_at": msg.created_at.isoformat()}

    @app.post("/support/tickets/{ticket_id}/messages-json")
    def send_message_json(ticket_id: str, body: SupportMessageJson, current: User = Depends(user), session: Session = Depends(db)):
        data = None
        mime = None
        if body.image_data_url:
            if len(body.image_data_url) > 7 * 1024 * 1024:
                raise HTTPException(413, "图片超过 5 MiB")
            header, separator, encoded = body.image_data_url.partition(",")
            if not separator or not header.endswith(";base64") or not header.startswith("data:image/"):
                raise HTTPException(422, "图片编码无效")
            mime = header[5:-7]
            try:
                data = base64.b64decode(encoded, validate=True)
            except binascii.Error:
                raise HTTPException(422, "图片编码无效") from None
        return persist_support_message(ticket_id, body.text, data, mime, current, session)

    @app.get("/support/messages/{message_id}/image")
    def message_image(message_id: str, current: User = Depends(user), session: Session = Depends(db)):
        msg = session.get(Message, message_id)
        if not msg or not msg.image_ref:
            raise HTTPException(404, "图片不存在")
        ticket_for(session, msg.ticket_id, current)
        return FileResponse(config.object_dir / msg.image_ref, headers={"Cache-Control": "private, no-store"})

    @app.post("/admin/support/tickets/{ticket_id}/close")
    def close_ticket(ticket_id: str, current: User = Depends(admin), session: Session = Depends(db)):
        ticket = ticket_for(session, ticket_id, current)
        ticket.status = "closed"
        session.add(Audit(id=uid(), admin_id=current.id, action="close_ticket", target_id=ticket_id, detail={}))
        session.commit()
        return {"id": ticket.id, "status": ticket.status}

    @app.websocket("/realtime")
    async def realtime(ws: WebSocket):
        await ws.accept()
        try:
            first = await asyncio.wait_for(ws.receive_json(), timeout=5)
            claims = decode_access_claims(str(first.get("access_token", "")), config.jwt_secret)
            user_id = str(claims["sub"])
            last = ""
            while True:
                with factory() as session:
                    current = session.get(User, user_id)
                    if not current or not current.active or claims.get("ver", 0) != current.auth_version:
                        await ws.close(code=4401)
                        return
                    if current.role == "admin":
                        pending = session.scalar(select(func.count()).select_from(RechargeOrder).where(RechargeOrder.status.in_(["pending_review", "preallocated"])))
                        messages = session.scalar(select(func.count()).select_from(Message))
                        snapshot = f"{pending}:{messages}"
                    else:
                        wallet = session.get(Wallet, current.id)
                        order_count = session.scalar(select(func.count()).select_from(RechargeOrder).where(RechargeOrder.user_id == current.id, RechargeOrder.status == "unpaid"))
                        message_count = session.scalar(select(func.count()).select_from(Message).join(Ticket, Message.ticket_id == Ticket.id).where(Ticket.user_id == current.id))
                        snapshot = f"{wallet.available}:{wallet.reserved}:{order_count}:{message_count}"
                if snapshot != last:
                    await ws.send_json({"kind": "sync", "snapshot": snapshot})
                    last = snapshot
                try:
                    message = await asyncio.wait_for(ws.receive(), timeout=2)
                    if message["type"] == "websocket.disconnect":
                        return
                except asyncio.TimeoutError:
                    pass
        except (WebSocketDisconnect, asyncio.TimeoutError, asyncio.CancelledError, Exception):
            return

    operator_assets = Path(__file__).with_name("operator_web")
    if not operator_assets.is_dir():
        operator_assets = Path(__file__).resolve().parents[1] / "cloud-operator" / "src"
    if config.production:
        try:
            hashes = json.loads((operator_assets / "manifest.json").read_text(encoding="utf-8"))["sha256"]
            if any(hashlib.sha256((operator_assets / name).read_bytes()).hexdigest() != hashes[name]
                   for name in ("index.html", "main.js", "style.css", "user-tools.js", "revenue.js", "operator-icon.png")):
                raise ValueError("operator assets mismatch")
        except (OSError, ValueError, KeyError):
            raise RuntimeError("运营 Web 资源缺失或不一致，请运行 scripts/sync_cloud_operator_web.py 后重新构建") from None
    if operator_assets.is_dir():
        app.mount("/admin", StaticFiles(directory=operator_assets, html=True), name="operator-web")
    return app
