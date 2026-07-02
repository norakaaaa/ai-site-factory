"""Worker pool: consumes tasks, runs the processor, and applies the retry/DLQ policy.

Separation of concerns:
  * ReliableQueue owns Redis mechanics (delivery, delay, DLQ).
  * ``classify`` (app.errors) owns the retry-vs-dead-letter decision.
  * ``process_fn`` owns generation (agents/providers) and RAISES typed provider errors on failure.
  * WorkerPool wires them together and writes lifecycle transitions to the TaskStore.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Optional

from app.config import Settings
from app.errors import Action, classify
from app.models import TaskRecord, TaskStatus
from app.queue.backoff import compute_backoff_ms
from app.queue.redis_queue import Delivery, ReliableQueue
from app.stores import TaskStore

log = logging.getLogger("worker")

# (record) -> (content_domain, content_slug); raises typed provider errors on failure.
ProcessFn = Callable[[TaskRecord], Awaitable[tuple[str, str]]]
# (record, event, content_ref, error) -> None; best-effort, must not raise.
NotifyFn = Callable[[TaskRecord, str, Optional[dict], Optional[dict]], Awaitable[None]]


class WorkerPool:
    def __init__(
        self,
        queue: ReliableQueue,
        task_store: TaskStore,
        process_fn: ProcessFn,
        settings: Settings,
        notify_fn: Optional[NotifyFn] = None,
    ):
        self.queue = queue
        self.task_store = task_store
        self.process_fn = process_fn
        self.notify_fn = notify_fn
        self.s = settings
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task] = []

    # ── lifecycle ──────────────────────────────────────────────────────────────
    def start(self) -> None:
        for i in range(self.s.worker_concurrency):
            self._tasks.append(asyncio.create_task(self._worker_loop(f"worker-{i}")))
        self._tasks.append(asyncio.create_task(self._scheduler_loop()))
        self._tasks.append(asyncio.create_task(self._reaper_loop()))
        self._tasks.append(asyncio.create_task(self._snapshot_loop()))

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    # ── loops ──────────────────────────────────────────────────────────────────
    async def _worker_loop(self, name: str) -> None:
        while not self._stop.is_set():
            try:
                for d in await self.queue.read(name, count=1, block_ms=2000):
                    await self._handle(d)
            except asyncio.CancelledError:
                break
            except Exception:  # never let a worker loop die
                log.exception("worker %s loop error", name)
                await asyncio.sleep(0.5)

    async def _scheduler_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.queue.promote_due()
            except Exception:
                log.exception("scheduler error")
            await asyncio.sleep(1.0)

    async def _reaper_loop(self) -> None:
        while not self._stop.is_set():
            try:
                for d in await self.queue.reap_stale("reaper", count=10):
                    await self._reclaim(d)
            except Exception:
                log.exception("reaper error")
            await asyncio.sleep(max(1.0, self.s.claim_idle_ms / 1000 / 2))

    async def _snapshot_loop(self) -> None:
        while not self._stop.is_set():
            try:
                stats = await self.queue.stats()
                stats["counts"] = await self.task_store.counts_by_status()
                await self.task_store.write_queue_snapshot(stats)
            except Exception:
                log.exception("snapshot error")
            await asyncio.sleep(self.s.queue_snapshot_interval_s)

    # ── one delivery ───────────────────────────────────────────────────────────
    async def _handle(self, d: Delivery) -> None:
        record = await self.task_store.get_task(d.task_id)
        if record is None:
            await self.queue.ack(d.msg_id)  # orphan; nothing to do
            return
        record.attempts = d.attempt  # keep the record (and its webhook payload) current
        await self.task_store.mark_started(d.task_id, d.attempt)
        try:
            domain, slug = await self.process_fn(record)
        except Exception as exc:  # classified below
            await self._on_failure(d, record, exc)
            return
        await self.task_store.mark_completed(d.task_id, content_domain=domain, content_slug=slug)
        await self.queue.ack(d.msg_id)
        record.status = TaskStatus.COMPLETED
        record.content_domain, record.content_slug = domain, slug
        await self._notify(record, "task.completed", {"domain": domain, "slug": slug}, None)

    async def _on_failure(self, d: Delivery, record: TaskRecord, exc: BaseException) -> None:
        decision = classify(exc)
        err = {"class": decision.error_class.value, "message": decision.message}
        # max_retries = retries after the first attempt, so retry while attempt <= max_retries
        # (attempt 1 = initial try). Total attempts = max_retries + 1.
        should_retry = decision.action == Action.RETRY and d.attempt <= self.s.max_retries
        if should_retry:
            delay = compute_backoff_ms(d.attempt, self.s, decision.retry_after_ms)
            await self.queue.schedule_retry(d.task_id, d.attempt + 1, delay)
            await self.queue.ack(d.msg_id)
            await self.task_store.mark_retrying(d.task_id, d.attempt, err)
            log.info("task %s retry in %dms (attempt %d, %s)",
                     d.task_id, delay, d.attempt, decision.error_class.value)
        else:
            await self.queue.dead_letter(d.task_id, d.attempt, err)
            await self.queue.ack(d.msg_id)
            await self.task_store.mark_failed(
                d.task_id, status=TaskStatus.FAILED, error=err, attempts=d.attempt
            )
            record.status = TaskStatus.FAILED
            record.error = err
            log.warning("task %s dead-lettered (%s): %s",
                        d.task_id, decision.error_class.value, decision.message)
            await self._notify(record, "task.failed", None, err)

    async def _reclaim(self, d: Delivery) -> None:
        """A reclaimed message means its worker died mid-task (idle > CLAIM_IDLE_MS). Count the
        reclaim against the retry budget — otherwise a task that deterministically crashes its
        worker (e.g. OOM) would be re-delivered forever, never reaching the DLQ — then requeue
        for a fresh attempt, or dead-letter once the budget is exhausted."""
        record = await self.task_store.get_task(d.task_id)
        if record is None:
            await self.queue.ack(d.msg_id)
            return
        err = {"class": "transient", "message": "reclaimed after worker stall/crash"}
        if d.attempt <= self.s.max_retries:
            delay = compute_backoff_ms(d.attempt, self.s)
            await self.queue.schedule_retry(d.task_id, d.attempt + 1, delay)
            await self.queue.ack(d.msg_id)
            await self.task_store.mark_retrying(d.task_id, d.attempt, err)
            log.warning("reclaimed stranded task %s → retry (attempt %d)", d.task_id, d.attempt)
        else:
            await self.queue.dead_letter(d.task_id, d.attempt, err)
            await self.queue.ack(d.msg_id)
            await self.task_store.mark_failed(
                d.task_id, status=TaskStatus.FAILED, error=err, attempts=d.attempt
            )
            record.status, record.error, record.attempts = TaskStatus.FAILED, err, d.attempt
            log.warning("reclaimed task %s exhausted retries → DLQ", d.task_id)
            await self._notify(record, "task.failed", None, err)

    async def _notify(
        self, record: TaskRecord, event: str, content_ref: Optional[dict], error: Optional[dict]
    ) -> None:
        if not self.notify_fn or not record.callback_url:
            return
        try:
            await self.notify_fn(record, event, content_ref, error)
        except Exception:
            log.exception("webhook notify failed for task %s", record.id)
