"""API-key authentication with roles.

Roles:  provider (sends transactions and SIM-change events)
        analyst  (reads flagged transactions and the audit log)
        admin    (everything, plus key management and audit verification)

Keys are random, shown once at creation, and stored only as a SHA-256 hash.
Repeated bad keys from one client address are blocked for a while (brute-force protection).
"""
import hashlib
import secrets
from dataclasses import dataclass

from fastapi import Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .db import ApiKeyRecord

ROLES = ("provider", "analyst", "admin")


@dataclass(frozen=True)
class Principal:
    id: int
    name: str
    role: str


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_api_key(db: Session, name: str, role: str, actor: str) -> tuple[ApiKeyRecord, str]:
    """Create a key and log it. Returns (record, plaintext key). The plaintext cannot be recovered later."""
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    key = "pg_" + secrets.token_urlsafe(32)
    rec = ApiKeyRecord(name=name, role=role, key_hash=hash_key(key), key_prefix=key[:10])
    db.add(rec)
    db.flush()
    audit.append(db, actor, "key_created", {"key_id": rec.id, "name": name, "role": role})
    return rec, key


def require(*roles: str):
    """FastAPI dependency: authenticate, authorise by role, and apply the per-key rate limit."""
    def dependency(request: Request, x_api_key: str | None = Header(default=None)) -> Principal:
        st = request.app.state
        ip = request.client.host if request.client else "unknown"

        is_blocked, wait = st.fail_limiter.blocked(ip)
        if is_blocked:
            raise HTTPException(429, "Too many failed attempts. Try again later.",
                                headers={"Retry-After": str(wait)})

        record = None
        if x_api_key:
            with st.session_factory() as db:
                record = db.scalars(select(ApiKeyRecord).where(ApiKeyRecord.key_hash == hash_key(x_api_key))).first()
        if record is None or not record.active:
            st.fail_limiter.record(ip)
            raise HTTPException(401, "Missing or invalid API key", headers={"WWW-Authenticate": "ApiKey"})

        if record.role != "admin" and record.role not in roles:
            raise HTTPException(403, "This key's role cannot access this endpoint")

        allowed, wait = st.limiter.hit(f"key:{record.id}")
        if not allowed:
            raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": str(wait)})

        return Principal(id=record.id, name=record.name, role=record.role)

    return dependency
