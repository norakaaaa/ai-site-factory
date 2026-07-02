"""HMAC-SHA256 webhook signing + verification (constant-time, with replay protection).

Signature is over ``f"{timestamp}.{raw_body}"`` so a captured body can't be replayed with a new
timestamp. The verifier ships for integrators to copy.
"""
from __future__ import annotations

import hashlib
import hmac
import time

_PREFIX = "sha256="


def sign(secret: str, timestamp: str, body: str) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256)
    return _PREFIX + mac.hexdigest()


def verify_signature(
    secret: str,
    timestamp: str,
    body: str,
    header: str,
    *,
    tolerance_s: int = 300,
    now: float | None = None,
) -> bool:
    """True iff the signature matches and the timestamp is within tolerance."""
    now = time.time() if now is None else now
    try:
        if abs(now - int(timestamp)) > tolerance_s:
            return False
    except (TypeError, ValueError):
        return False
    expected = sign(secret, timestamp, body)
    return hmac.compare_digest(expected, header or "")
