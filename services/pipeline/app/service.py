"""Composition root: builds and holds the wired components, and the enqueue helper.

Kept separate from FastAPI so the same container can be built in tests without HTTP.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Optional

from app.agents.processor import Processor
from app.agents.registry import AgentRegistry
from app.config import Settings
from app.db.mongo import MongoContentStore
from app.db.postgres import PostgresTaskStore
from app.models import TaskRecord, TaskRequest, TaskStatus
from app.providers import build_registry
from app.queue.redis_queue import ReliableQueue
from app.queue.worker import WorkerPool
from app.webhooks.sender import WebhookSender


@dataclass
class Container:
    settings: Settings
    task_store: PostgresTaskStore
    content_store: MongoContentStore
    queue: ReliableQueue
    agents: AgentRegistry
    processor: Processor
    workers: WorkerPool
    webhooks: WebhookSender

    @classmethod
    async def build(cls, settings: Settings) -> "Container":
        providers = build_registry(settings)
        task_store = await PostgresTaskStore.connect(settings.database_url)
        content_store = await MongoContentStore.connect(settings.mongo_url, settings.mongo_db)
        queue = await ReliableQueue.connect(settings)
        agents = AgentRegistry(providers)
        processor = Processor(providers, agents, content_store, settings)

        async def get_secret(tenant: str) -> str:
            t = await task_store.get_tenant(tenant)
            return t["webhook_secret"] if t else settings.default_webhook_secret

        webhooks = WebhookSender(settings, get_secret, task_store.record_webhook_delivery)
        workers = WorkerPool(
            queue, task_store, processor.process, settings, notify_fn=webhooks.notify
        )
        return cls(settings, task_store, content_store, queue, agents, processor, workers, webhooks)

    async def aclose(self) -> None:
        await self.workers.stop()
        await self.webhooks.close()
        await self.queue.close()
        await self.task_store.close()
        self.content_store.close()


def derive_idempotency_key(req: TaskRequest, header: Optional[str]) -> str:
    if header:
        return header
    raw = json.dumps(
        {"tenant": req.tenant, "task": req.task, "slug": req.slug, "input": req.input},
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _placeholder(task_id: str, req: TaskRequest, idem_key: str) -> TaskRecord:
    # For the tiny window where a concurrent creator holds the idem claim but hasn't committed
    # its row yet — return a minimal view rather than 404.
    return TaskRecord(
        id=task_id, tenant=req.tenant, task=req.task, status=TaskStatus.QUEUED,
        idempotency_key=idem_key, slug=req.slug, input=req.input,
    )


async def enqueue_one(
    c: Container, req: TaskRequest, idem_header: Optional[str] = None
) -> tuple[TaskRecord, bool]:
    """Idempotently enqueue a task. Returns (record, created)."""
    idem_key = derive_idempotency_key(req, idem_header)
    task_id = str(uuid.uuid4())  # canonical dashed form — matches the DB read path
    prior = await c.queue.claim_idempotency(idem_key, task_id)
    if prior is not None:
        existing = await c.task_store.get_by_idempotency(idem_key)
        return (existing or _placeholder(prior, req, idem_key)), False

    # The Redis claim says "new", but the durable record may already exist if the idem entry
    # expired (24h TTL) or Redis was flushed since the initial request. Honor Postgres so a
    # safe client retry returns the existing task instead of hitting the UNIQUE constraint (500).
    durable = await c.task_store.get_by_idempotency(idem_key)
    if durable is not None:
        return durable, False

    record = TaskRecord(
        id=task_id,
        tenant=req.tenant,
        task=req.task,
        agent_key=req.agent_key or c.agents.default_key(req.task),
        status=TaskStatus.QUEUED,
        attempts=0,
        idempotency_key=idem_key,
        input=req.input,
        slug=req.slug,
        callback_url=req.callback_url,
    )
    await c.task_store.create_task(record)
    try:
        await c.queue.push_ready(task_id, attempt=1)
    except Exception:
        # Enqueue failed after the row + claim were created. Roll both back so the caller's
        # idempotent retry can cleanly re-enqueue instead of stranding a 'queued' row forever.
        await c.task_store.delete_task(task_id)
        await c.queue.release_idempotency(idem_key)
        raise
    return record, True
