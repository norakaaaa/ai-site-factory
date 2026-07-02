"""Postgres-backed TaskStore — durable task history + observability (implements stores.TaskStore)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import asyncpg

from app.models import TaskRecord, TaskStatus

_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


class PostgresTaskStore:
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    # ── setup ────────────────────────────────────────────────────────────────
    @classmethod
    async def connect(cls, dsn: str) -> "PostgresTaskStore":
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10)
        store = cls(pool)
        await store._apply_migrations()
        return store

    async def _apply_migrations(self) -> None:
        for path in sorted(_MIGRATIONS_DIR.glob("*.sql")):
            sql = path.read_text()
            async with self._pool.acquire() as conn:
                await conn.execute(sql)

    async def close(self) -> None:
        await self._pool.close()

    async def ping(self) -> bool:
        async with self._pool.acquire() as conn:
            return await conn.fetchval("SELECT 1") == 1

    # ── task lifecycle ─────────────────────────────────────────────────────────
    async def create_task(self, record: TaskRecord) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO tasks (id, tenant, task, agent_key, status, attempts,
                                   idempotency_key, input, slug, callback_url)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                ON CONFLICT (id) DO NOTHING
                """,
                record.id, record.tenant, record.task, record.agent_key,
                record.status.value, record.attempts, record.idempotency_key,
                json.dumps(record.input), record.slug, record.callback_url,
            )

    async def delete_task(self, task_id: str) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM tasks WHERE id = $1", task_id)

    async def get_task(self, task_id: str) -> Optional[TaskRecord]:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM tasks WHERE id = $1", task_id)
        return _row_to_record(row) if row else None

    async def get_by_idempotency(self, key: str) -> Optional[TaskRecord]:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM tasks WHERE idempotency_key = $1", key)
        return _row_to_record(row) if row else None

    async def mark_started(self, task_id: str, attempts: int) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """UPDATE tasks SET status='processing', attempts=$2,
                   started_at=COALESCE(started_at, now()) WHERE id=$1""",
                task_id, attempts,
            )

    async def mark_retrying(self, task_id: str, attempts: int, error: dict[str, Any]) -> None:
        # Between attempts the task is back in the queue, not terminally failed.
        async with self._pool.acquire() as conn:
            await conn.execute(
                """UPDATE tasks SET status='queued', attempts=$2, error=$3 WHERE id=$1""",
                task_id, attempts, json.dumps(error),
            )

    async def mark_completed(self, task_id: str, *, content_domain: str, content_slug: str) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """UPDATE tasks SET status='completed', error=NULL,
                   content_domain=$2, content_slug=$3, finished_at=now() WHERE id=$1""",
                task_id, content_domain, content_slug,
            )

    async def mark_failed(
        self, task_id: str, *, status: TaskStatus, error: dict[str, Any], attempts: int
    ) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """UPDATE tasks SET status=$2, error=$3, attempts=$4, finished_at=now()
                   WHERE id=$1""",
                task_id, status.value, json.dumps(error), attempts,
            )

    async def counts_by_status(self) -> dict[str, int]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT status, count(*) AS n FROM tasks GROUP BY status")
        return {r["status"]: r["n"] for r in rows}

    async def record_webhook_delivery(
        self, task_id: str, attempt: int, status_code: Optional[int], outcome: str
    ) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO webhook_deliveries (task_id, attempt, status_code, outcome)
                   VALUES ($1,$2,$3,$4)""",
                task_id, attempt, status_code, outcome,
            )

    async def write_queue_snapshot(self, snapshot: dict[str, Any]) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO queue_snapshots (ready, delayed, dlq, in_flight, counts)
                   VALUES ($1,$2,$3,$4,$5)""",
                snapshot.get("ready", 0), snapshot.get("delayed", 0), snapshot.get("dlq", 0),
                snapshot.get("in_flight", 0), json.dumps(snapshot.get("counts", {})),
            )

    # ── admin: tenants ─────────────────────────────────────────────────────────
    async def upsert_tenant(self, t: dict[str, Any]) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO tenants (id, display_name, domain, template, webhook_secret, callback_url)
                   VALUES ($1,$2,$3,$4,$5,$6)
                   ON CONFLICT (id) DO UPDATE SET display_name=EXCLUDED.display_name,
                     domain=EXCLUDED.domain, template=EXCLUDED.template,
                     webhook_secret=EXCLUDED.webhook_secret, callback_url=EXCLUDED.callback_url""",
                t["id"], t["display_name"], t["domain"], t.get("template", "standard"),
                t.get("webhook_secret", "change-me-in-real-deployments"), t.get("callback_url"),
            )

    async def get_tenant(self, slug: str) -> Optional[dict[str, Any]]:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM tenants WHERE id = $1", slug)
        return dict(row) if row else None

    async def list_tenants(self) -> list[dict[str, Any]]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM tenants ORDER BY id")
        return [dict(r) for r in rows]


def _row_to_record(row: asyncpg.Record) -> TaskRecord:
    d = dict(row)
    return TaskRecord(
        id=str(d["id"]),
        tenant=d["tenant"],
        task=d["task"],
        agent_key=d["agent_key"],
        status=TaskStatus(d["status"]),
        attempts=d["attempts"],
        idempotency_key=d["idempotency_key"],
        input=json.loads(d["input"]) if isinstance(d["input"], str) else (d["input"] or {}),
        slug=d["slug"],
        callback_url=d["callback_url"],
        error=(json.loads(d["error"]) if isinstance(d["error"], str) else d["error"]),
        content_domain=d["content_domain"],
        content_slug=d["content_slug"],
    )
