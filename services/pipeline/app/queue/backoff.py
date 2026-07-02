"""Exponential backoff with jitter. Pure function — unit-tested without Redis."""
from __future__ import annotations

import random
from typing import Optional

from app.config import Settings


def compute_backoff_ms(
    attempt: int, settings: Settings, retry_after_ms: Optional[int] = None
) -> int:
    """Delay before the next attempt.

    ``attempt`` is the attempt number that just failed (1-based). Grows as
    base * 2**(attempt-1), capped at max_backoff, then jittered by ±jitter_pct to avoid a
    thundering herd. A provider-supplied ``retry_after_ms`` (rate limits) is treated as a floor.
    """
    attempt = max(1, attempt)
    base = settings.backoff_base_ms * (2 ** (attempt - 1))
    base = min(base, settings.max_backoff_ms)
    jitter = base * settings.backoff_jitter_pct
    delay = base + random.uniform(-jitter, jitter)
    delay = max(0.0, delay)
    if retry_after_ms is not None:
        delay = max(delay, float(retry_after_ms))
    return int(delay)
