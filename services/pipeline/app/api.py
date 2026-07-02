"""HTTP surface (see docs/specs/03-pipeline-agents.md). Routes read the wired Container from
app.state; business logic lives in app.service and the domain modules."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException, Request, Response

from app.models import BulkTaskRequest, TaskRequest
from app.service import Container, enqueue_one
from app.webhooks.signing import verify_signature

router = APIRouter()


def _c(request: Request) -> Container:
    return request.app.state.container


# ── generation ───────────────────────────────────────────────────────────────
@router.post("/tasks", status_code=201)
async def create_task(
    req: TaskRequest,
    request: Request,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    record, created = await enqueue_one(_c(request), req, idempotency_key)
    response.status_code = 201 if created else 200
    return {"task_id": record.id, "status": record.status.value, "created": created}


@router.post("/tasks/bulk")
async def create_tasks_bulk(body: BulkTaskRequest, request: Request) -> dict[str, Any]:
    c = _c(request)
    results = []
    for t in body.tasks:
        record, created = await enqueue_one(c, t)
        results.append({"task_id": record.id, "tenant": t.tenant, "created": created})
    return {"enqueued": len(results), "tasks": results}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, request: Request) -> dict[str, Any]:
    record = await _c(request).task_store.get_task(task_id)
    if not record:
        raise HTTPException(404, "task not found")
    return record.model_dump()


# ── observability ────────────────────────────────────────────────────────────
@router.get("/queue/stats")
async def queue_stats(request: Request) -> dict[str, Any]:
    c = _c(request)
    stats = await c.queue.stats()
    stats["counts"] = await c.task_store.counts_by_status()
    return stats


@router.get("/dlq")
async def list_dlq(request: Request, limit: int = 100) -> dict[str, Any]:
    entries = await _c(request).queue.list_dlq(limit)
    return {"count": len(entries), "entries": entries}


@router.post("/dlq/{dlq_id}/replay")
async def replay_dlq(dlq_id: str, request: Request) -> dict[str, Any]:
    c = _c(request)
    res = await c.queue.replay_dlq(dlq_id)
    if not res:
        raise HTTPException(404, "dlq entry not found")
    # Reflect the requeue in the durable record so /tasks/{id} and /queue/stats stop reporting
    # a replayed task as failed until a worker reprocesses it.
    await c.task_store.mark_retrying(
        res["task_id"], 0, {"class": "replayed", "message": "requeued from DLQ"}
    )
    return {"replayed": dlq_id, "task_id": res["task_id"], "new_message_id": res["new_message_id"]}


# ── admin (replaces the CMS): tenants ────────────────────────────────────────
@router.post("/admin/tenants", status_code=201)
async def create_tenant(tenant: dict[str, Any], request: Request) -> dict[str, Any]:
    c = _c(request)
    for field in ("id", "display_name", "domain"):
        if field not in tenant:
            raise HTTPException(422, f"missing field: {field}")
    await c.task_store.upsert_tenant(tenant)      # source of truth (Postgres), holds secrets
    # Mirror ONLY non-secret fields to Mongo — the web service reads this and must never see
    # webhook_secret or callback_url.
    await c.content_store.upsert_tenant({
        "id": tenant["id"],
        "display_name": tenant["display_name"],
        "domain": tenant["domain"],
        "template": tenant.get("template", "standard"),
        "created_at": tenant.get("created_at"),
    })
    return {"id": tenant["id"]}


@router.get("/admin/tenants")
async def list_tenants(request: Request) -> dict[str, Any]:
    tenants = await _c(request).task_store.list_tenants()
    return {"count": len(tenants), "tenants": [_json_safe(t) for t in tenants]}


# ── demo webhook receiver (spec 04) ──────────────────────────────────────────
@router.post("/hooks/demo")
async def demo_hook(
    request: Request,
    x_signature: str = Header(default="", alias="X-Signature"),
    x_timestamp: str = Header(default="", alias="X-Timestamp"),
) -> dict[str, Any]:
    c = _c(request)
    raw = (await request.body()).decode()
    import json as _json

    try:
        payload = _json.loads(raw or "{}")
    except _json.JSONDecodeError:
        raise HTTPException(400, "invalid JSON body")
    tenant = await c.task_store.get_tenant(payload.get("tenant", ""))
    secret = tenant["webhook_secret"] if tenant else c.settings.default_webhook_secret
    ok = verify_signature(
        secret, x_timestamp, raw, x_signature,
        tolerance_s=c.settings.webhook_timestamp_tolerance_s,
    )
    if not ok:
        raise HTTPException(400, "invalid signature")
    return {"received": True, "event": payload.get("event"), "task_id": payload.get("task_id")}


# ── health ───────────────────────────────────────────────────────────────────
@router.get("/healthz")
async def healthz(request: Request) -> dict[str, Any]:
    c = _c(request)
    checks = {}
    for name, coro in (
        ("redis", c.queue.ping()),
        ("postgres", c.task_store.ping()),
        ("mongo", c.content_store.ping()),
    ):
        try:
            checks[name] = bool(await coro)
        except Exception as exc:  # surface which dependency is down
            checks[name] = f"error: {exc}"
    healthy = all(v is True for v in checks.values())
    return {"status": "ok" if healthy else "degraded", "checks": checks}


def _json_safe(row: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}
