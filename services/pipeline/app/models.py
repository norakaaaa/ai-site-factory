"""Shared data models (the contract between API, workers, providers, and stores)."""
from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# ── Content taxonomy ──────────────────────────────────────────────────────────
class ContentType(str, Enum):
    ECOMMERCE = "ecommerce"
    LOCAL_SERVICES = "local-services"
    SMALL_BUSINESS = "small-business"
    EDUCATION = "education"
    GENERIC = "generic"


# ── Provider I/O ─────────────────────────────────────────────────────────────
class TextRequest(BaseModel):
    prompt: str
    system: Optional[str] = None
    max_tokens: int = 800
    temperature: float = 0.7
    metadata: dict[str, Any] = Field(default_factory=dict)


class TextResult(BaseModel):
    text: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0


class ImageRequest(BaseModel):
    prompt: str
    size: str = "1024x1024"
    style: str = "photo"


class ImageResult(BaseModel):
    url_or_data: str
    alt: str = ""
    provider: str
    model: str
    latency_ms: int = 0


# ── Task lifecycle ───────────────────────────────────────────────────────────
class TaskStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskRequest(BaseModel):
    """Inbound generation request (POST /tasks)."""

    tenant: str
    task: str = "seo-article"
    agent_key: Optional[str] = None
    input: dict[str, Any] = Field(default_factory=dict)
    slug: str
    callback_url: Optional[str] = None


class BulkTaskRequest(BaseModel):
    tasks: list[TaskRequest]


class TaskRecord(BaseModel):
    """Durable task state (mirrors the Postgres `tasks` row)."""

    id: str
    tenant: str
    task: str
    agent_key: Optional[str] = None
    status: TaskStatus = TaskStatus.QUEUED
    attempts: int = 0
    idempotency_key: str
    input: dict[str, Any] = Field(default_factory=dict)
    slug: str
    callback_url: Optional[str] = None
    error: Optional[dict[str, Any]] = None
    content_domain: Optional[str] = None
    content_slug: Optional[str] = None


# ── Generated content (mirrors the Mongo `content` document, spec 05) ────────
class ContentSection(BaseModel):
    heading: str
    body: str


class CallToAction(BaseModel):
    label: str
    href: str


class ContentDocument(BaseModel):
    domain: str
    slug: str
    tenant: str
    content_type: ContentType
    title: str
    meta_description: str
    sections: list[ContentSection]
    cta: CallToAction
    hero_image: Optional[ImageResult] = None
    agent_key: str
    generated_at: str  # ISO-8601; stamped by the worker

    def mongo_id(self) -> str:
        return f"{self.domain}::{self.slug}"
