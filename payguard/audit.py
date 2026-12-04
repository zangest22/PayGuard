"""Tamper-evident audit log: every entry's hash covers the previous entry's hash (a hash chain).

Editing or deleting a past entry breaks the chain from that point on. Deleting the newest entries
cannot be detected from the database alone, so record the head hash (returned by /audit/verify)
somewhere outside the database from time to time.
"""
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AuditRecord, utcnow

GENESIS = "0" * 64


def _digest(prev: str, ts: str, actor: str, action: str, detail: str) -> str:
    return hashlib.sha256(f"{prev}|{ts}|{actor}|{action}|{detail}".encode()).hexdigest()


def append(db: Session, actor: str, action: str, detail: dict) -> AuditRecord:
    """Add an entry. Call while holding the app's write lock so two writers cannot fork the chain."""
    last = db.scalars(select(AuditRecord).order_by(AuditRecord.id.desc()).limit(1)).first()
    prev = last.hash if last else GENESIS
    ts = utcnow().isoformat()
    detail_json = json.dumps(detail, sort_keys=True, separators=(",", ":"), default=str)
    rec = AuditRecord(ts=ts, actor=actor, action=action, detail=detail_json, prev_hash=prev,
                      hash=_digest(prev, ts, actor, action, detail_json))
    db.add(rec)
    db.flush()
    return rec


def verify(db: Session, checkpoint: tuple[int, str] | None = None) -> dict:
    """Check the hash chain. The chain alone cannot reveal that the NEWEST entries were deleted, so pass a
    checkpoint (entry count, head hash) saved somewhere else earlier: the log must still contain that exact entry."""
    prev = GENESIS
    count = 0
    checkpoint_hash = None
    for rec in db.scalars(select(AuditRecord).order_by(AuditRecord.id)):
        expected = _digest(rec.prev_hash, rec.ts, rec.actor, rec.action, rec.detail)
        if rec.prev_hash != prev or rec.hash != expected:
            return {"ok": False, "entries": count, "first_bad_id": rec.id, "head_hash": prev, "reason": "broken chain"}
        prev = rec.hash
        count += 1
        if checkpoint and count == checkpoint[0]:
            checkpoint_hash = rec.hash
    result = {"ok": True, "entries": count, "first_bad_id": None, "head_hash": prev, "reason": None}
    if checkpoint and checkpoint_hash != checkpoint[1]:
        result.update(ok=False, reason="entries missing or rewritten since the checkpoint"
                      if count < checkpoint[0] else "checkpoint entry does not match")
    return result
