"""First-party prompt templates. The inferred content-type selects headings, CTA, and image style.

These are written from scratch and parameterised by content-type. The same plan drives both the
mock and any real provider — switching providers changes quality/cost, not the content shape.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models import CallToAction, ContentType


@dataclass
class SectionSpec:
    heading: str
    prompt: str


@dataclass
class ContentPlan:
    title: str
    meta_description: str
    cta: CallToAction
    image_prompt: str
    image_style: str
    sections: list[SectionSpec]


_CTA: dict[ContentType, CallToAction] = {
    ContentType.ECOMMERCE: CallToAction(label="Shop now", href="/products"),
    ContentType.LOCAL_SERVICES: CallToAction(label="Book a visit", href="/contact"),
    ContentType.SMALL_BUSINESS: CallToAction(label="Get in touch", href="/contact"),
    ContentType.EDUCATION: CallToAction(label="Start learning", href="/courses"),
    ContentType.GENERIC: CallToAction(label="Learn more", href="/about"),
}

_HEADINGS: dict[ContentType, list[str]] = {
    ContentType.ECOMMERCE: ["Product overview", "Key features", "Why buy from us"],
    ContentType.LOCAL_SERVICES: ["Our service", "What to expect", "Serving your area"],
    ContentType.SMALL_BUSINESS: ["About us", "What we offer", "Work with us"],
    ContentType.EDUCATION: ["Course overview", "What you'll learn", "Who it's for"],
    ContentType.GENERIC: ["Overview", "Why it matters", "Get started"],
}

_IMAGE_STYLE: dict[ContentType, str] = {
    ContentType.ECOMMERCE: "product",
    ContentType.LOCAL_SERVICES: "photo",
    ContentType.SMALL_BUSINESS: "photo",
    ContentType.EDUCATION: "illustration",
    ContentType.GENERIC: "photo",
}


def build_plan(content_type: ContentType, task_input: dict[str, Any]) -> ContentPlan:
    title = str(task_input.get("title") or "Untitled page").strip()
    keywords = ", ".join(str(k) for k in (task_input.get("keywords") or [])) or title
    industry = content_type.value.replace("-", " ")

    sections = [
        SectionSpec(
            heading=h,
            prompt=(
                f"Write a concise, helpful '{h}' section for a {industry} web page titled "
                f"'{title}'. Focus on: {keywords}. Plain, trustworthy tone. No fabricated claims."
            ),
        )
        for h in _HEADINGS[content_type]
    ]

    return ContentPlan(
        title=title,
        meta_description=f"{title} — {industry} information and services. {keywords}."[:155],
        cta=_CTA[content_type],
        image_prompt=f"{title}: hero image for a {industry} website",
        image_style=_IMAGE_STYLE[content_type],
        sections=sections,
    )
