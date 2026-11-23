from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
import struct
import time
from uuid import uuid4

import jwt
from pwdlib import PasswordHash
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session

from .db import SessionToken, User, utcnow
from sqlalchemy import select

PASSWORDS = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return PASSWORDS.hash(password)


def verify_password(password: str, encoded: str) -> bool:
    return PASSWORDS.verify(password, encoded)


def password_vault(config) -> Fernet:
    # 开发环境使用确定性的隔离密钥；生产必须显式提供独立密钥，避免与 JWT 轮换耦合。
    key = config.account_password_key or base64.urlsafe_b64encode(hashlib.sha256((config.jwt_secret + ':account-password-v1').encode()).digest()).decode()
    return Fernet(key.encode())


def revoke_user_sessions(session: Session, user: User):
    user.auth_version += 1
    for token in session.scalars(select(SessionToken).where(SessionToken.user_id == user.id, SessionToken.revoked == False)):
        token.revoked = True


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def access_token(user: User, secret: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user.id, "role": user.role, "ver": user.auth_version or 0, "iat": now, "exp": now + timedelta(minutes=15)}, secret, algorithm="HS256")


def decode_access(token: str, secret: str) -> str:
    return str(decode_access_claims(token, secret)["sub"])


def decode_access_claims(token: str, secret: str) -> dict:
    claims = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["sub", "exp", "iat"]})
    return claims


def issue_tokens(session: Session, user: User, secret: str) -> dict:
    refresh = secrets.token_urlsafe(48)
    session.add(SessionToken(id=str(uuid4()), user_id=user.id, token_hash=token_digest(refresh), expires_at=utcnow() + timedelta(days=30)))
    return {"access_token": access_token(user, secret), "refresh_token": refresh, "token_type": "bearer", "expires_in": 900}


def rotate_refresh(session: Session, refresh: str, secret: str) -> dict | None:
    owner = session.scalar(select(SessionToken.user_id).where(SessionToken.token_hash == token_digest(refresh)))
    if not owner:
        return None
    user = session.scalar(select(User).where(User.id == owner).with_for_update())
    entry = session.query(SessionToken).filter_by(token_hash=token_digest(refresh), revoked=False).with_for_update().one_or_none()
    if not entry or entry.expires_at.replace(tzinfo=timezone.utc) < utcnow():
        return None
    if not user or not user.active:
        return None
    entry.revoked = True
    return issue_tokens(session, user, secret)


def verify_totp(secret: str, code: str) -> bool:
    if not secret or not code.isdigit() or len(code) != 6:
        return False
    try:
        key = base64.b32decode(secret.upper().replace(" ", "") + "=" * ((8 - len(secret) % 8) % 8))
    except (ValueError, base64.binascii.Error):
        return False
    for offset in (-1, 0, 1):
        counter = int(time.time() // 30) + offset
        digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
        pos = digest[-1] & 15
        expected = str((struct.unpack(">I", digest[pos:pos + 4])[0] & 0x7fffffff) % 1_000_000).zfill(6)
        if hmac.compare_digest(code, expected):
            return True
    return False
