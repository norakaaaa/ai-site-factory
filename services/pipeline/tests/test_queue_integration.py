"""Redis-backed queue mechanics. Skipped automatically when Redis isn't reachable, so the pure
unit tests still run anywhere. Run against the compose Redis with:

    REDIS_TEST_URL=redis://localhost:6379/15 pytest tests/test_queue_integration.py
"""
import os

import pytest
import pytest_asyncio

from app.config import Settings
from app.queue.redis_queue import ReliableQueue

TEST_URL = os.environ.get("REDIS_TEST_URL", "redis://localhost:6379/15")


@pytest_asyncio.fixture
async def queue():
    settings = Settings(redis_url=TEST_URL)
    try:
        q = await ReliableQueue.connect(settings)
        await q.ping()
    except Exception:
        pytest.skip("Redis not available at REDIS_TEST_URL")
    await q.r.flushdb()
    await q.setup()
    yield q
    await q.r.flushdb()
    await q.close()


async def test_idempotent_claim(queue: ReliableQueue):
    assert await queue.claim_idempotency("key-1", "task-a") is None      # newly claimed
    assert await queue.claim_idempotency("key-1", "task-b") == "task-a"  # duplicate → first id


async def test_push_read_ack(queue: ReliableQueue):
    await queue.push_ready("task-a", attempt=1)
    got = await queue.read("w1", count=1, block_ms=500)
    assert [d.task_id for d in got] == ["task-a"]
    await queue.ack(got[0].msg_id)
    assert (await queue.stats())["in_flight"] == 0


async def test_delayed_promotion(queue: ReliableQueue):
    await queue.schedule_retry("task-a", next_attempt=2, delay_ms=0)
    assert await queue.promote_due() == 1
    got = await queue.read("w1", count=1, block_ms=500)
    assert got[0].task_id == "task-a" and got[0].attempt == 2


async def test_dead_letter_and_replay(queue: ReliableQueue):
    await queue.dead_letter("task-a", attempt=5, error={"class": "permanent", "message": "nope"})
    entries = await queue.list_dlq()
    assert len(entries) == 1 and entries[0]["task_id"] == "task-a"
    new_id = await queue.replay_dlq(entries[0]["dlq_id"])
    assert new_id is not None
    assert await queue.list_dlq() == []
    got = await queue.read("w1", count=1, block_ms=500)
    assert got[0].task_id == "task-a" and got[0].attempt == 1  # replay resets attempts
