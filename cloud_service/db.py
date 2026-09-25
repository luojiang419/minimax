from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, create_engine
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
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    wallet = relationship("Wallet", uselist=False, back_populates="user")


class PasswordReset(Base):
    __tablename__ = "cloud_password_resets"
    user_id = Column(String(36), ForeignKey("cloud_users.id"), primary_key=True)
    code_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    sent_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    attempts = Column(Integer, nullable=False, default=0)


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
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        if session.get(PoolGuard, 1) is None:
            session.add(PoolGuard(id=1))
            session.commit()
    return sessionmaker(engine, expire_on_commit=False)
