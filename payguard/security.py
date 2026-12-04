"""Privacy helpers. Never store or log raw phone numbers (MSISDNs) in analytics."""
import hashlib
import hmac
import os


def is_production() -> bool:
    return os.environ.get("PAYGUARD_ENV", "development").lower() == "production"


def _secret() -> bytes:
    secret = os.environ.get("PAYGUARD_HASH_SECRET")
    if not secret:
        if is_production():          # never silently fall back to a public value in a real deployment
            raise RuntimeError("PAYGUARD_HASH_SECRET must be set when PAYGUARD_ENV=production")
        secret = "dev-only-change-me"
    if is_production() and len(secret) < 32:
        raise RuntimeError("PAYGUARD_HASH_SECRET must be at least 32 characters")
    return secret.encode()


def hash_msisdn(msisdn: str) -> str:
    """Keyed hash (HMAC-SHA256) so hashes cannot be rebuilt by guessing phone numbers."""
    normalised = "".join(ch for ch in msisdn if ch.isdigit())
    return hmac.new(_secret(), normalised.encode(), hashlib.sha256).hexdigest()[:32]
