"""Typed provider errors and the single error-classification decision point.

Classification lives here so there is exactly one place that decides retry-vs-dead-letter.
Provider adapters (see providers/) raise these typed errors; the worker calls ``classify``.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class ErrorClass(str, Enum):
    TRANSIENT = "transient"
    RATE_LIMIT = "ratelimit"
    PERMANENT = "permanent"


class ProviderError(Exception):
    """Base for provider failures. Carries the classification."""

    error_class: ErrorClass = ErrorClass.TRANSIENT

    def __init__(self, message: str, *, retry_after_ms: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.retry_after_ms = retry_after_ms


class TransientProviderError(ProviderError):
    """Temporary failure (timeout, 5xx, connection reset). Safe to retry."""

    error_class = ErrorClass.TRANSIENT


class RateLimitError(ProviderError):
    """Provider throttled us (HTTP 429). Retry, honoring retry_after when given."""

    error_class = ErrorClass.RATE_LIMIT


class PermanentProviderError(ProviderError):
    """Non-retryable (bad request, auth, unsupported). Straight to the dead-letter queue."""

    error_class = ErrorClass.PERMANENT


class Action(str, Enum):
    RETRY = "retry"
    DEAD_LETTER = "dead_letter"


@dataclass(frozen=True)
class Decision:
    action: Action
    error_class: ErrorClass
    retry_after_ms: Optional[int]
    message: str


def classify(exc: BaseException) -> Decision:
    """Map any exception to a retry/dead-letter decision.

    - PermanentProviderError            -> dead-letter immediately.
    - RateLimitError / TransientError   -> retry (rate-limit may carry retry_after).
    - Anything else (uncaught/unknown)  -> treat as transient (fail-safe); the worker's
      attempt budget still sends it to the DLQ once retries are exhausted.
    """
    if isinstance(exc, PermanentProviderError):
        return Decision(Action.DEAD_LETTER, ErrorClass.PERMANENT, None, str(exc))
    if isinstance(exc, ProviderError):
        return Decision(Action.RETRY, exc.error_class, exc.retry_after_ms, str(exc))
    # Unknown error: be conservative but don't crash the worker.
    return Decision(Action.RETRY, ErrorClass.TRANSIENT, None, f"unclassified: {exc!r}")
