"""Deterministic, offline mock providers — the default so the demo runs with zero API keys.

Output is derived from a hash of the request (stable across runs, good for tests). A configurable
failure-injection mode lets the README/demo show retries, backoff, and the DLQ working live.
"""
from __future__ import annotations

import asyncio
import hashlib
import random

from app.config import Settings
from app.errors import PermanentProviderError, RateLimitError, TransientProviderError
from app.models import ImageRequest, ImageResult, TextRequest, TextResult

_FAIL_EXC = {
    "transient": lambda: TransientProviderError("mock: injected transient failure"),
    "ratelimit": lambda: RateLimitError("mock: injected rate limit", retry_after_ms=1000),
    "permanent": lambda: PermanentProviderError("mock: injected permanent failure"),
}


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


class _MockBase:
    def __init__(self, settings: Settings):
        self._settings = settings

    async def _simulate(self) -> None:
        """Simulate latency and optionally inject a classified failure.

        The failure roll is random per call (not seeded), so a 'transient' failure can clear on
        retry — that's the whole point of the retry layer. Content output stays deterministic
        (hash-based) regardless, so tests are stable when the fail rate is 0.
        """
        await asyncio.sleep(self._settings.mock_latency_ms / 1000)
        rate = self._settings.mock_fail_rate
        if rate > 0 and random.random() < rate:
            make = _FAIL_EXC.get(self._settings.mock_fail_mode, _FAIL_EXC["transient"])
            raise make()


class MockTextProvider(_MockBase):
    name = "mock-text"

    async def generate_text(self, req: TextRequest) -> TextResult:
        await self._simulate()
        h = _digest(req.prompt)
        body = (
            f"{req.prompt.strip()[:80]}\n\n"
            f"This is deterministic mock copy (seed {h[:8]}). Swap TEXT_PROVIDER=claude for real "
            f"generation behind the same interface."
        )
        return TextResult(
            text=body,
            provider=self.name,
            model="mock-1",
            prompt_tokens=len(req.prompt.split()),
            completion_tokens=len(body.split()),
            latency_ms=self._settings.mock_latency_ms,
        )


class MockImageProvider(_MockBase):
    name = "mock-image"

    async def generate_image(self, req: ImageRequest) -> ImageResult:
        await self._simulate()
        h = _digest(req.prompt, req.size, req.style)
        # A stable placeholder reference (no network): data URI-ish token keyed by the prompt.
        return ImageResult(
            url_or_data=f"mock-image://{h[:16]}?size={req.size}&style={req.style}",
            alt=req.prompt[:120],
            provider=self.name,
            model="mock-img-1",
            latency_ms=self._settings.mock_latency_ms,
        )
