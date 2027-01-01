"""Stateless HMAC-SHA256 signed tokens for subscriber preferences, unsubscribe, and feedback links.

Token format: `<subscriber_id>.<purpose>.<token_version>.<hex_hmac_sha256>`
Payload signed: `<subscriber_id>:<purpose>:<token_version>`
Rotation: increment `subscribers.token_version` in Postgres.
"""

from __future__ import annotations

import hashlib
import hmac

VALID_PURPOSES = frozenset({"manage", "unsub", "feedback"})


def _compute_sig(subscriber_id: str, purpose: str, token_version: int, secret: str) -> str:
    payload = f"{subscriber_id}:{purpose}:{token_version}".encode()
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_manage_token(subscriber_id: str, purpose: str, token_version: int, secret: str) -> str:
    """Create a signed stateless token; raises ValueError if secret is empty or purpose invalid."""
    if not secret:
        raise ValueError("MANAGE_TOKEN_SECRET must be configured to sign subscriber tokens.")
    if purpose not in VALID_PURPOSES:
        raise ValueError(f"Unsupported token purpose: {purpose!r}")
    sid = subscriber_id.strip()
    if not sid or "." in sid or ":" in sid:
        raise ValueError("Invalid subscriber_id for token signing.")
    ver = int(token_version)
    sig = _compute_sig(sid, purpose, ver, secret)
    return f"{sid}.{purpose}.{ver}.{sig}"


def verify_manage_token(
    token: str,
    secret: str,
    *,
    expected_purpose: str | None = None,
) -> tuple[str, str, int] | None:
    """Verify HMAC signature and optional purpose; return `(subscriber_id, purpose, token_version)` or None."""
    if not secret or not token:
        return None
    parts = token.strip().split(".")
    if len(parts) != 4:
        return None
    sid, purpose, ver_raw, sig = parts
    if purpose not in VALID_PURPOSES:
        return None
    if expected_purpose is not None and purpose != expected_purpose:
        return None
    try:
        ver = int(ver_raw)
    except ValueError:
        return None
    expected = _compute_sig(sid, purpose, ver, secret)
    if not hmac.compare_digest(sig.lower(), expected.lower()):
        return None
    return (sid, purpose, ver)
