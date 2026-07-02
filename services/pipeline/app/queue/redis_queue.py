"""ReliableQueue — the Redis-Streams reliable queue with a delay queue and a dead-letter queue.

Design (see docs/specs/02-queue-reliability.md):
  * `tasks:ready`   Stream + consumer group `workers` — at-least-once delivery with a pending list.
  * `tasks:delayed` Sorted set (score = due epoch-ms) — backoff/retry parking lot.
  * `tasks:dlq`     Stream — terminal failures, never auto-drained.
  * `idem:{key}`    String (SET NX) — idempotent enqueue.

Each stream entry carries a small JSON envelope `{task_id, attempt}` in field `data`; the full
task record lives in Postgres. `attempt` travels in the envelope (not the delivery count) so a
retry that is re-added after a delay keeps an authoritative, monotonic attempt number.
"""
from __future__ import annotations

import json
import time
from typing import Any, NamedTuple, Optional

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from app.config import Settings


def _now_ms() -> int:
    return int(time.time() * 1000)


class Delivery(NamedTuple):
    msg_id: str
    task_id: str
    attempt: int


class ReliableQueue:
    def __init__(self, redis: Redis, settings: Settings):
        self.r = redis
        self.s = settings

    @classmethod
    async def connect(cls, settings: Settings) -> "ReliableQueue":
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        q = cls(redis, settings)
        await q.setup()
        return q

    async def setup(self) -> None:
        try:
            await self.r.xgroup_create(
                self.s.stream_ready, self.s.consumer_group, id="0", mkstream=True
            )
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    async def ping(self) -> bool:
        return bool(await self.r.ping())

    async def close(self) -> None:
        await self.r.aclose()

    # ── idempotent enqueue ─────────────────────────────────────────────────────
    async def claim_idempotency(self, key: str, task_id: str, ttl_s: int = 86_400) -> Optional[str]:
        """Reserve an idempotency key. Returns None if newly claimed (caller owns enqueue),
        or the existing task_id if this key was already used."""
        existing = await self.r.set(f"idem:{key}", task_id, nx=True, ex=ttl_s, get=True)
        return existing  # None → newly set; else the prior task_id

    async def release_idempotency(self, key: str) -> None:
        """Release a claim (used to roll back a failed enqueue so a retry can re-claim)."""
        await self.r.delete(f"idem:{key}")

    async def push_ready(self, task_id: str, attempt: int = 1) -> str:
        envelope = json.dumps({"task_id": task_id, "attempt": attempt})
        return await self.r.xadd(self.s.stream_ready, {"data": envelope})

    # ── consuming ──────────────────────────────────────────────────────────────
    async def read(self, consumer: str, count: int = 1, block_ms: int = 2000) -> list[Delivery]:
        resp = await self.r.xreadgroup(
            self.s.consumer_group, consumer,
            {self.s.stream_ready: ">"}, count=count, block=block_ms,
        )
        return _parse_stream_resp(resp)

    async def ack(self, msg_id: str) -> None:
        await self.r.xack(self.s.stream_ready, self.s.consumer_group, msg_id)
        await self.r.xdel(self.s.stream_ready, msg_id)

    # ── retry / delay ──────────────────────────────────────────────────────────
    async def schedule_retry(self, task_id: str, next_attempt: int, delay_ms: int) -> None:
        member = json.dumps({"task_id": task_id, "attempt": next_attempt})
        await self.r.zadd(self.s.zset_delayed, {member: _now_ms() + delay_ms})

    async def promote_due(self, limit: int = 100) -> int:
        """Move due delayed entries back onto the ready stream. Returns count promoted."""
        due = await self.r.zrangebyscore(self.s.zset_delayed, 0, _now_ms(), start=0, num=limit)
        promoted = 0
        for member in due:
            # Enqueue BEFORE removing from the delayed set: a crash in between leaves the entry
            # to be promoted again (a tolerated duplicate — downstream writes are idempotent
            # upserts) rather than dropping the task entirely (a loss).
            data = json.loads(member)
            await self.push_ready(data["task_id"], data["attempt"])
            await self.r.zrem(self.s.zset_delayed, member)
            promoted += 1
        return promoted

    # ── dead-letter ────────────────────────────────────────────────────────────
    async def dead_letter(self, task_id: str, attempt: int, error: dict[str, Any]) -> str:
        return await self.r.xadd(
            self.s.stream_dlq,
            {"task_id": task_id, "attempt": str(attempt), "error": json.dumps(error),
             "at": str(_now_ms())},
        )

    async def list_dlq(self, limit: int = 100) -> list[dict[str, Any]]:
        entries = await self.r.xrange(self.s.stream_dlq, count=limit)
        out = []
        for msg_id, fields in entries:
            out.append({
                "dlq_id": msg_id,
                "task_id": fields.get("task_id"),
                "attempt": int(fields.get("attempt", 0)),
                "error": json.loads(fields.get("error", "{}")),
                "at": int(fields.get("at", 0)),
            })
        return out

    async def replay_dlq(self, dlq_id: str) -> Optional[dict[str, Any]]:
        entries = await self.r.xrange(self.s.stream_dlq, min=dlq_id, max=dlq_id, count=1)
        if not entries:
            return None
        _, fields = entries[0]
        task_id = fields["task_id"]
        new_id = await self.push_ready(task_id, attempt=1)
        await self.r.xdel(self.s.stream_dlq, dlq_id)
        return {"new_message_id": new_id, "task_id": task_id}

    # ── stale-message recovery ─────────────────────────────────────────────────
    async def reap_stale(self, consumer: str, count: int = 10) -> list[Delivery]:
        """Reclaim messages whose worker died (idle beyond CLAIM_IDLE_MS)."""
        # XAUTOCLAIM returns (next_cursor, claimed_messages, deleted_ids) on redis>=6.2.
        resp = await self.r.xautoclaim(
            self.s.stream_ready, self.s.consumer_group, consumer,
            min_idle_time=self.s.claim_idle_ms, start_id="0-0", count=count,
        )
        claimed = resp[1] if len(resp) >= 2 else []
        return _parse_messages(claimed)

    # ── observability ──────────────────────────────────────────────────────────
    async def stats(self) -> dict[str, int]:
        ready = await self.r.xlen(self.s.stream_ready)
        delayed = await self.r.zcard(self.s.zset_delayed)
        dlq = await self.r.xlen(self.s.stream_dlq)
        try:
            pending = await self.r.xpending(self.s.stream_ready, self.s.consumer_group)
            in_flight = pending["pending"] if isinstance(pending, dict) else (pending[0] or 0)
        except ResponseError:
            in_flight = 0
        return {"ready": ready, "delayed": delayed, "dlq": dlq, "in_flight": in_flight}


def _parse_stream_resp(resp: Any) -> list[Delivery]:
    if not resp:
        return []
    out: list[Delivery] = []
    for _stream, messages in resp:
        out.extend(_parse_messages(messages))
    return out


def _parse_messages(messages: Any) -> list[Delivery]:
    out: list[Delivery] = []
    for msg_id, fields in messages or []:
        if not fields or "data" not in fields:
            continue  # tombstone from XDEL surfaced by autoclaim
        data = json.loads(fields["data"])
        out.append(Delivery(msg_id=msg_id, task_id=data["task_id"], attempt=int(data["attempt"])))
    return out
