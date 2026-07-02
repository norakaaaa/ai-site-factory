"""WebhookSender — delivers signed task events with exponential-backoff retries.

Reuses the queue's backoff policy but keeps an independent attempt budget so a slow receiver never
stalls generation throughput. Delivery attempts are recorded to the TaskStore for observability.
``notify`` matches the worker's NotifyFn signature and never raises.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Awaitable, Callable, Optional

import httpx

from app.config import Settings
from app.models import TaskRecord
from app.queue.backoff import compute_backoff_ms
from app.webhooks.signing import sign

log = logging.getLogger("webhooks")

SecretResolver = Callable[[str], Awaitable[str]]
DeliveryRecorder = Callable[[str, int, Optional[int], str], Awaitable[None]]


class WebhookSender:
    def __init__(
        self,
        settings: Settings,
        get_secret: SecretResolver,
        record_delivery: DeliveryRecorder,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.s = settings
        self.get_secret = get_secret
        self.record_delivery = record_delivery
        self._client = client or httpx.AsyncClient(timeout=settings.webhook_timeout_ms / 1000)

    async def close(self) -> None:
        await self._client.aclose()

    def _build_payload(
        self, record: TaskRecord, event: str, content_ref: Optional[dict], error: Optional[dict]
    ) -> dict:
        return {
            "event": event,
            "task_id": record.id,
            "tenant": record.tenant,
            "agent_key": record.agent_key,
            "status": record.status.value,
            "slug": record.slug,
            "content_ref": content_ref,
            "attempts": record.attempts,
            "error": error,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

    async def notify(
        self, record: TaskRecord, event: str, content_ref: Optional[dict], error: Optional[dict]
    ) -> None:
        if not record.callback_url:
            return
        secret = await self.get_secret(record.tenant) or self.s.default_webhook_secret
        body = json.dumps(self._build_payload(record, event, content_ref, error))

        max_attempts = self.s.webhook_max_retries + 1
        for attempt in range(1, max_attempts + 1):
            ts = str(int(time.time()))
            headers = {
                "Content-Type": "application/json",
                "X-Signature": sign(secret, ts, body),
                "X-Timestamp": ts,
                "X-Task-Id": record.id,
                "X-Event": event,
            }
            status_code: Optional[int] = None
            try:
                resp = await self._client.post(record.callback_url, content=body, headers=headers)
                status_code = resp.status_code
                if 200 <= status_code < 300:
                    await self.record_delivery(record.id, attempt, status_code, "delivered")
                    return
                if status_code < 500 and status_code != 429:
                    # Permanent (bad request/auth) — do not retry.
                    await self.record_delivery(record.id, attempt, status_code, "failed")
                    log.warning("webhook %s permanent %s for task %s",
                                record.callback_url, status_code, record.id)
                    return
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                log.info("webhook attempt %d transport error: %s", attempt, exc)

            if attempt >= max_attempts:
                await self.record_delivery(record.id, attempt, status_code, "failed")
                log.warning("webhook to %s gave up after %d attempts", record.callback_url, attempt)
                return
            await self.record_delivery(record.id, attempt, status_code, "retrying")
            await asyncio.sleep(compute_backoff_ms(attempt, self.s) / 1000)
