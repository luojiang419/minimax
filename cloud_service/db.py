from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, create_engine, inspect, text
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "cloud_users"
    id = Column(String(36), primary_key=True)
    email = Column(String(254), unique=True, nullable=False, index=True)
    name = Column(String(80), unique=True, nullable=False, index=True)
    password_hash = Column(Text, nullable=False)
    role = Column(String(16), nullable=False, default="user")
    active = Column(Boolean, nullable=False, default=True)
    managed_account = Column(Boolean, nullable=False, default=False)
    password_ciphertext = Column(Text, nullable=True)
    auth_version = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    wallet = relationship("Wallet", uselist=False, back_populates="user")


class PasswordReset(Base):
    __tablename__ = "cloud_password_resets"
    user_id = Column(String(36), ForeignKey("cloud_users.id"), primary_key=True)
    code_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    sent_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    attempts = Column(Integer, nullable=False, default=0)
    status = Column(String(16), nullable=False, default="pending")


class Wallet(Base):
    __tablename__ = "cloud_wallets"
    user_id = Column(String(36), ForeignKey("cloud_users.id"), primary_key=True)
    available = Column(Integer, nullable=False, default=0)
    reserved = Column(Integer, nullable=False, default=0)
    user = relationship("User", back_populates="wallet")


class WalletEntry(Base):
    __tablename__ = "cloud_wallet_entries"
    __table_args__ = (UniqueConstraint("kind", "source_id", name="uq_wallet_entry_source"),)
    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("cloud_users.id"), nullable=False, index=True)
    kind = Column(String(40), nullable=False)
    source_id = Column(String(36), nullable=False)
    available_delta = Column(Integer, nullable=False, default=0)
    reserved_delta = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class RechargeOrder(Base):
    __tablename__ = "cloud_recharge_orders"
    __table_args__ = (UniqueConstraint("user_id", "request_key", name="uq_user_order_request"),)
    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("cloud_users.id"), nullable=False, index=True)
    request_key = Column(String(100), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    points = Column(Integer, nullable=False)
    method = Column(String(16), nullable=False)
    status = Column(String(24), nullable=False, default="pending_review", index=True)
    proof_ref = Column(String(100), nullable=True)
    payment_reference = Column(String(100), nullable=True, unique=True)
    reviewed_by = Column(String(36), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class CloudJob(Base):
    __tablename__ = "cloud_platform_jobs"
    __table_args__ = (UniqueConstraint("user_id", "request_key", name="uq_user_job_request"),)
    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("cloud_users.id"), nullable=False, index=True)
    request_key = Column(String(100), nullable=False)
    payload_ref = Column(String(100), nullable=False)
    resolution = Column(String(12), nullable=False)
    ratio = Column(String(8), nullable=False)
    duration = Column(Integer, nullable=False)
    quoted_points = Column(Integer, nullable=False)
    charged_points = Column(Integer, nullable=True)
    status = Column(String(24), nullable=False, default="queued", index=True)
    upstream_id = Column(String(128), nullable=True, unique=True)
    estimated_remaining_seconds = Column(Integer, nullable=True)
    eta_updated_at = Column(DateTime(timezone=True), nullable=True)
    result_url = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Ticket(Base):
    __tablename__ = "cloud_support_tickets"
    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("cloud_users.id"), nullable=False, index=True)
    status = Column(String(16), nullable=False, default="open")
    subject = Column(String(120), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class Message(Base):
    __tablename__ = "cloud_support_messages"
    id = Column(String(36), primary_key=True)
    ticket_id = Column(String(36), ForeignKey("cloud_support_tickets.id"), nullable=False, index=True)
    sender_id = Column(String(36), ForeignKey("cloud_users.id"), nullable=False)
    text = Column(Text, nullable=False, default="")
    image_ref = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class SessionToken(Base):
    __tablename__ = "cloud_session_tokens"
    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("cloud_users.id"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked = Column(Boolean, nullable=False, default=False)


class Audit(Base):
    __tablename__ = "cloud_admin_audit"
    id = Column(String(36), primary_key=True)
    admin_id = Column(String(36), ForeignKey("cloud_users.id"), nullable=False)
    action = Column(String(50), nullable=False)
    target_id = Column(String(128), nullable=False)
    detail = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class PoolGuard(Base):
    __tablename__ = "cloud_pool_guard"
    id = Column(Integer, primary_key=True)


def make_session_factory(url: str):
    options = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    engine = create_engine(url, pool_pre_ping=True, **options)
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("SELECT pg_advisory_xact_lock(693091)"))
        tables = set(inspect(connection).get_table_names())
        if "cloud_schema_version" in tables:
            version = connection.execute(text("SELECT version FROM cloud_schema_version")).scalar_one_or_none()
            if version is not None and version > 5:
                raise RuntimeError(f"数据库版本 {version} 高于当前程序支持的版本 5")
        else:
            version = None
        if "cloud_users" not in tables:
            Base.metadata.create_all(connection)
        else:
            if "cloud_platform_jobs" not in tables:
                raise RuntimeError("云服务数据库结构不完整，停止启动")
            if "cloud_password_resets" not in tables:
                raise RuntimeError("密码找回数据表缺失，停止启动")
            columns = {column["name"] for column in inspect(connection).get_columns("cloud_password_resets")}
            if "status" not in columns:
                connection.execute(text("ALTER TABLE cloud_password_resets ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'expired'"))
            user_columns = {column["name"] for column in inspect(connection).get_columns("cloud_users")}
            for name, declaration in (("managed_account", "BOOLEAN NOT NULL DEFAULT FALSE"),
                                      ("password_ciphertext", "TEXT"), ("auth_version", "INTEGER NOT NULL DEFAULT 0")):
                if name not in user_columns:
                    connection.execute(text(f"ALTER TABLE cloud_users ADD COLUMN {name} {declaration}"))
        # ETA 为可选附加列，保持 schema 5 兼容，让旧 API/worker 可忽略新增字段回滚。
        job_columns = {column["name"] for column in inspect(connection).get_columns("cloud_platform_jobs")}
        if connection.dialect.name == "postgresql":
            connection.execute(text("SET LOCAL lock_timeout='5s'"))
        for name, declaration in (("estimated_remaining_seconds", "INTEGER"), ("eta_updated_at", "TIMESTAMP WITH TIME ZONE")):
            if name not in job_columns:
                connection.execute(text(f"ALTER TABLE cloud_platform_jobs ADD COLUMN {name} {declaration}"))
        connection.execute(text("CREATE TABLE IF NOT EXISTS cloud_schema_version (version INTEGER NOT NULL)"))
        if version is None:
            connection.execute(text("INSERT INTO cloud_schema_version (version) VALUES (5)"))
        elif version < 5:
            connection.execute(text("UPDATE cloud_schema_version SET version = 5"))
    with sessionmaker(engine)() as session:
        if session.get(PoolGuard, 1) is None:
            session.add(PoolGuard(id=1))
            session.commit()
    return sessionmaker(engine, expire_on_commit=False)
