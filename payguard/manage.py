"""Command-line admin tool.

    python -m payguard.manage create-key --name first-admin --role admin
    python -m payguard.manage verify-audit

Uses DATABASE_URL (default: sqlite:///./payguard.db).
"""
import argparse
import os
import sys

from . import audit
from .auth import ROLES, create_api_key
from .db import Base, make_engine, make_session_factory


def create_key(database_url: str, name: str, role: str, actor: str = "cli") -> str:
    """Create tables if needed and a new API key. Returns the plaintext key (shown once)."""
    db_engine = make_engine(database_url)
    Base.metadata.create_all(db_engine)
    with make_session_factory(db_engine)() as db:
        _, key = create_api_key(db, name, role, actor=actor)
        db.commit()
    return key


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="payguard.manage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("create-key", help="create an API key (shown once)")
    ck.add_argument("--name", required=True)
    ck.add_argument("--role", required=True, choices=ROLES)
    va = sub.add_parser("verify-audit", help="check the audit log hash chain")
    va.add_argument("--checkpoint", help="ENTRIES:HASH printed earlier by audit-checkpoint (detects deleted entries)")
    sub.add_parser("audit-checkpoint", help="print ENTRIES:HASH; store it OUTSIDE this server (e.g. daily)")
    args = ap.parse_args(argv)

    db_engine = make_engine(os.environ.get("DATABASE_URL", "sqlite:///./payguard.db"))
    Base.metadata.create_all(db_engine)
    with make_session_factory(db_engine)() as db:
        if args.cmd == "create-key":
            rec, key = create_api_key(db, args.name, args.role, actor="cli")
            db.commit()
            print(f"Created {rec.role} key '{rec.name}'. Store it now, it cannot be shown again:\n{key}")
            return 0
        if args.cmd == "audit-checkpoint":
            result = audit.verify(db)
            if not result["ok"]:
                print(result)
                return 1
            print(f"{result['entries']}:{result['head_hash']}")
            return 0
        checkpoint = None
        if args.checkpoint:
            n, _, h = args.checkpoint.partition(":")
            checkpoint = (int(n), h)
        result = audit.verify(db, checkpoint)
        print(result)
        return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
