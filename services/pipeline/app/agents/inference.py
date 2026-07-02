"""Infer the content industry from task input.

Deterministic keyword heuristic — transparent and unit-testable. Documented as swappable for an
LLM classifier behind the same signature.
"""
from __future__ import annotations

from typing import Any

from app.models import ContentType

_KEYWORDS: dict[ContentType, set[str]] = {
    ContentType.ECOMMERCE: {
        "shop", "buy", "product", "products", "price", "cart", "store", "sale", "order",
        "checkout", "shipping", "catalog",
    },
    ContentType.LOCAL_SERVICES: {
        "repair", "install", "installation", "service", "services", "maintenance", "plumbing",
        "cleaning", "hvac", "electrician", "contractor", "technician", "roofing",
    },
    ContentType.EDUCATION: {
        "course", "courses", "learn", "lesson", "tutorial", "class", "study", "student",
        "exam", "curriculum", "training", "workshop",
    },
    ContentType.SMALL_BUSINESS: {
        "consulting", "agency", "studio", "bakery", "cafe", "boutique", "freelance", "salon",
        "workshop", "handmade",
    },
}


def infer_content_type(task_input: dict[str, Any]) -> ContentType:
    title = str(task_input.get("title", ""))
    keywords = task_input.get("keywords", []) or []
    tokens = {t.lower() for t in title.replace("/", " ").split()}
    tokens |= {str(k).lower() for k in keywords}

    best, best_score = ContentType.GENERIC, 0
    for ctype, words in _KEYWORDS.items():
        score = len(tokens & words)
        if score > best_score:
            best, best_score = ctype, score
    return best
