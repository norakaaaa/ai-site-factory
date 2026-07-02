"""Mongo-backed ContentStore — the read-only-at-serve content store (write side lives here).

The pipeline writes content here; the web service reads it through a separate read-only user.
Documents are keyed by ``_id = "{domain}::{slug}"`` so every frontend read is a point lookup.
"""
from __future__ import annotations

from typing import Any, Optional

from motor.motor_asyncio import AsyncIOMotorClient

from app.models import ContentDocument, ContentType


class MongoContentStore:
    def __init__(self, client: AsyncIOMotorClient, db_name: str):
        self._client = client
        self._db = client[db_name]
        self.content = self._db["content"]
        self.tenants = self._db["tenants"]

    @classmethod
    async def connect(cls, url: str, db_name: str) -> "MongoContentStore":
        client = AsyncIOMotorClient(url)
        store = cls(client, db_name)
        await store._ensure_indexes()
        return store

    async def _ensure_indexes(self) -> None:
        # Names match scripts/mongo-init.js so this is a no-op when the init script already ran
        # (Mongo rejects same-key indexes created under a different name).
        await self.content.create_index(
            [("domain", 1), ("slug", 1)], unique=True, name="domain_slug_unique"
        )
        await self.tenants.create_index([("domain", 1)], unique=True, name="domain_unique")

    def close(self) -> None:
        self._client.close()

    async def ping(self) -> bool:
        await self._client.admin.command("ping")
        return True

    # ── content ────────────────────────────────────────────────────────────────
    async def upsert_content(self, doc: ContentDocument) -> None:
        payload = doc.model_dump()
        payload["_id"] = doc.mongo_id()
        # content_type is an enum → store its value
        payload["content_type"] = doc.content_type.value
        await self.content.replace_one({"_id": payload["_id"]}, payload, upsert=True)

    async def get_content(self, domain: str, slug: str) -> Optional[ContentDocument]:
        raw = await self.content.find_one({"domain": domain, "slug": slug})
        if not raw:
            return None
        raw.pop("_id", None)
        raw["content_type"] = ContentType(raw["content_type"])
        return ContentDocument(**raw)

    # ── tenants (mirror for the web service's runtime lookups) ──────────────────
    async def upsert_tenant(self, tenant: dict[str, Any]) -> None:
        doc = dict(tenant)
        doc["_id"] = doc["id"]
        await self.tenants.replace_one({"_id": doc["_id"]}, doc, upsert=True)

    async def get_tenant(self, slug: str) -> Optional[dict[str, Any]]:
        return await self.tenants.find_one({"_id": slug})

    async def get_tenant_by_domain(self, domain: str) -> Optional[dict[str, Any]]:
        return await self.tenants.find_one({"domain": domain})

    async def list_tenants(self) -> list[dict[str, Any]]:
        return [t async for t in self.tenants.find().sort("_id", 1)]
