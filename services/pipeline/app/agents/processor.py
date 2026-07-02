"""Processor — turns a task into a content document and writes it to the content store.

Raises typed provider errors (from the providers) on failure; the worker classifies them. Writes
are idempotent upserts keyed by (domain, slug), so a redelivered task can't duplicate content.
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.agents.inference import infer_content_type
from app.agents.registry import AgentRegistry
from app.agents.templates import build_plan
from app.config import Settings
from app.errors import PermanentProviderError
from app.models import ContentDocument, ContentSection, ImageRequest, TaskRecord, TextRequest
from app.providers import ProviderRegistry
from app.stores import ContentStore


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Processor:
    def __init__(
        self,
        providers: ProviderRegistry,
        agents: AgentRegistry,
        content_store: ContentStore,
        settings: Settings,
    ):
        self.providers = providers
        self.agents = agents
        self.content = content_store
        self.s = settings

    async def process(self, record: TaskRecord) -> tuple[str, str]:
        tenant = await self.content.get_tenant(record.tenant)
        if not tenant:
            # A missing tenant is a caller error — permanent, not worth retrying.
            raise PermanentProviderError(f"unknown tenant: {record.tenant!r}")
        domain = tenant["domain"]

        content_type = infer_content_type(record.input)
        plan = build_plan(content_type, record.input)
        agent = self.agents.resolve(record)

        sections: list[ContentSection] = []
        for spec in plan.sections:
            result = await self.providers.text.generate_text(
                TextRequest(
                    prompt=spec.prompt,
                    max_tokens=agent.text_params["max_tokens"],
                    temperature=agent.text_params["temperature"],
                    metadata={"tenant": record.tenant, "task": record.task},
                )
            )
            sections.append(ContentSection(heading=spec.heading, body=result.text))

        hero = None
        if agent.use_image:
            hero = await self.providers.image.generate_image(
                ImageRequest(prompt=plan.image_prompt, style=plan.image_style)
            )

        doc = ContentDocument(
            domain=domain,
            slug=record.slug,
            tenant=record.tenant,
            content_type=content_type,
            title=plan.title,
            meta_description=plan.meta_description,
            sections=sections,
            cta=plan.cta,
            hero_image=hero,
            agent_key=agent.agent_key,
            generated_at=_now_iso(),
        )
        await self.content.upsert_content(doc)
        return domain, record.slug
