import httpx

from app.config import Settings
from app.models import TaskRecord, TaskStatus
from app.webhooks.sender import WebhookSender


def _record() -> TaskRecord:
    return TaskRecord(
        id="t1", tenant="acme", task="seo-article", status=TaskStatus.COMPLETED,
        idempotency_key="k1", slug="home", callback_url="https://receiver.example/hook",
    )


def _sender(handler, recorded) -> WebhookSender:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = Settings(webhook_max_retries=3, backoff_base_ms=1, max_backoff_ms=2,
                        backoff_jitter_pct=0.0)

    async def get_secret(_tenant: str) -> str:
        return "whsec_demo"

    async def record(task_id, attempt, code, outcome):
        recorded.append(outcome)

    return WebhookSender(settings, get_secret, record, client=client)


async def test_retries_on_5xx_then_delivers():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 2 else httpx.Response(200)

    recorded: list[str] = []
    await _sender(handler, recorded).notify(_record(), "task.completed", {"slug": "home"}, None)
    assert calls["n"] == 2
    assert recorded[-1] == "delivered"


async def test_does_not_retry_on_4xx():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400)

    recorded: list[str] = []
    await _sender(handler, recorded).notify(_record(), "task.completed", {"slug": "home"}, None)
    assert calls["n"] == 1
    assert recorded == ["failed"]
