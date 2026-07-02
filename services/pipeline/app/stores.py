"""Storage protocols — the seam between business logic and datastores.

Queue/agents/api depend on these Protocols, not on concrete Postgres/Mongo classes, so the
persistence layer can be built and tested independently. Concrete implementations live in app/db/.
"""
from __future__ import annotations

from typing import Any, Optional, Protocol

from app.models import ContentDocument, TaskRecord, TaskStatus


class TaskStore(Protocol):
    """Durable task history + observability (Postgres)."""

    async def create_task(self, record: TaskRecord) -> None: ...

    async def delete_task(self, task_id: str) -> None: ...

    async def get_task(self, task_id: str) -> Optional[TaskRecord]: ...

    async def get_by_idempotency(self, key: str) -> Optional[TaskRecord]: ...

    async def mark_started(self, task_id: str, attempts: int) -> None: ...

    async def mark_retrying(
        self, task_id: str, attempts: int, error: dict[str, Any]
    ) -> None: ...

    async def mark_completed(
        self, task_id: str, *, content_domain: str, content_slug: str
    ) -> None: ...

    async def mark_failed(
        self, task_id: str, *, status: TaskStatus, error: dict[str, Any], attempts: int
    ) -> None: ...

    async def counts_by_status(self) -> dict[str, int]: ...

    async def record_webhook_delivery(
        self, task_id: str, attempt: int, status_code: Optional[int], outcome: str
    ) -> None: ...

    async def write_queue_snapshot(self, snapshot: dict[str, Any]) -> None: ...


class ContentStore(Protocol):
    """Read/write access to generated content + tenants (Mongo).

    The pipeline uses the read+write client; the web service uses a separate read-only user.
    """

    async def upsert_content(self, doc: ContentDocument) -> None: ...

    async def get_content(self, domain: str, slug: str) -> Optional[ContentDocument]: ...

    async def upsert_tenant(self, tenant: dict[str, Any]) -> None: ...

    async def get_tenant(self, slug: str) -> Optional[dict[str, Any]]: ...

    async def get_tenant_by_domain(self, domain: str) -> Optional[dict[str, Any]]: ...

    async def list_tenants(self) -> list[dict[str, Any]]: ...
