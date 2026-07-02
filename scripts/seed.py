#!/usr/bin/env python3
"""scripts/seed.py — seed fake tenants (and demo content) at whatever scale you want.

This is the script a reviewer dials up to feel the "one deployment, many sites, flat DB load"
property described in docs/specs/05-data-and-multitenancy.md: content is read by the `web`
service as a single indexed Mongo lookup per request, so seeding 50 tenants or 5000 shouldn't
change how that read path behaves.

Usage
-----
    # 50 tenants (default), content written straight to Mongo — fast, no pipeline required.
    python scripts/seed.py

    # Dial it up, via env or flag.
    SEED_TENANTS=5000 python scripts/seed.py
    python scripts/seed.py --tenants 5000

    # Drive it through the real pipeline instead (queue -> workers -> providers -> Mongo).
    SEED_MODE=pipeline PIPELINE_URL=http://localhost:8000 python scripts/seed.py

Environment (all optional; matching CLI flags take precedence)
----------------------------------------------------------------
    SEED_TENANTS      number of tenants to generate                          (default: 50)
    SEED_MODE         "direct"   -> write ContentDocument-shaped docs straight to Mongo
                      "pipeline" -> POST TaskRequest batches to the pipeline API instead
                                                                              (default: direct)
    MONGO_URL         Mongo connection string, needs read+write for direct mode
                                                        (default: mongodb://root:root@mongo:27017)
    MONGO_DB          database name                                          (default: factory)
    PIPELINE_URL      base URL of the pipeline service, pipeline mode only    (default: http://pipeline:8000)
    SEED_RANDOM_SEED  base seed for the deterministic RNG (reruns are stable) (default: 20260702)

Requires: motor, httpx — see scripts/requirements.txt (`pip install -r scripts/requirements.txt`).

Only clean verticals are used: ecommerce, local-services, small-business, education, generic.
All tenant domains are synthetic `*.example` names — nothing here resolves on the real internet.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from typing import Any, Iterator

try:
    from motor.motor_asyncio import AsyncIOMotorClient
    from pymongo import ReplaceOne
except ImportError:  # pragma: no cover
    print(
        "Missing dependency. Install with: pip install -r scripts/requirements.txt",
        file=sys.stderr,
    )
    raise

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None  # only required for --mode pipeline; direct mode doesn't need it


# ── Content verticals ──────────────────────────────────────────────────────────────────────────
CONTENT_TYPES = ["ecommerce", "local-services", "small-business", "education", "generic"]
# Must match the template names the web service knows (services/web/templates).
TEMPLATES = ["standard", "landing", "article"]

AGENT_KEY = "seo-article_mock-text_mock-image_v1"

NAME_PREFIXES = [
    "Summit", "Harbor", "Cedar", "Golden", "Silver Oak", "Bluebird", "Ironwood", "Maple",
    "Riverstone", "Copper", "Northgate", "Willow", "Granite", "Amber", "Lighthouse", "Foxglove",
    "Cobalt", "Wren", "Fernwood", "Brightwater",
]

# Per-vertical business-name suffixes and the extra pages (beyond home) each tenant gets.
# Page tuples are (slug, title). The slug is relative — the full Mongo key is "{domain}::{slug}".
VERTICAL_WORDS: dict[str, dict[str, list]] = {
    "ecommerce": {
        "suffixes": ["Goods", "Market", "Supply Co.", "Emporium", "Trading Co.", "Outfitters"],
        "pages": [
            ("collections/everyday-essentials", "Everyday Essentials"),
            ("collections/new-arrivals", "New Arrivals"),
            ("shipping-returns", "Shipping & Returns"),
        ],
    },
    "local-services": {
        "suffixes": ["Plumbing", "Electric", "HVAC", "Landscaping", "Roofing", "Pest Control", "Cleaning"],
        "pages": [
            ("services/emergency-repair", "Emergency Repair"),
            ("service-area", "Service Area"),
            ("contact", "Contact"),
        ],
    },
    "small-business": {
        "suffixes": ["Studio", "Cafe", "Bakery", "Boutique", "Workshop", "Collective"],
        "pages": [
            ("about", "About Us"),
            ("menu", "Menu"),
            ("contact", "Contact"),
        ],
    },
    "education": {
        "suffixes": ["Academy", "Learning Center", "Tutoring Co.", "Institute", "Prep School"],
        "pages": [
            ("courses/foundations", "Foundations Course"),
            ("admissions", "Admissions"),
            ("faq", "FAQ"),
        ],
    },
    "generic": {
        "suffixes": ["Consulting", "Group", "Partners", "Solutions", "Collective"],
        "pages": [
            ("services", "Services"),
            ("about", "About"),
            ("contact", "Contact"),
        ],
    },
}

# Short, vertical-flavored copy banks. Kept deliberately simple — this is demo content, not a
# copywriting engine — but varied enough that a reviewer scrolling through seeded sites sees
# plausible, distinct pages rather than the same paragraph everywhere.
COPY_BANK: dict[str, dict[str, Any]] = {
    "ecommerce": {
        "intro": [
            "{name} curates products that customers actually keep coming back for.",
            "Since day one, {name} has focused on quality over gimmicks.",
        ],
        "value_props": [
            "Free shipping on orders over $50, with easy returns within 30 days.",
            "Every item is checked by hand before it ships.",
            "Small-batch drops mean you won't see the same thing everywhere.",
        ],
        "cta_label": "Shop now",
    },
    "local-services": {
        "intro": [
            "{name} has served the local area with licensed, insured work for years.",
            "When something breaks, {name} shows up on time and does it right the first time.",
        ],
        "value_props": [
            "Same-day appointments for urgent issues.",
            "Upfront pricing — no surprise fees on the invoice.",
            "Fully licensed, bonded, and insured technicians.",
        ],
        "cta_label": "Book a visit",
    },
    "small-business": {
        "intro": [
            "{name} is a neighborhood favorite built on consistency and care.",
            "{name} started as a single storefront and grew one happy regular at a time.",
        ],
        "value_props": [
            "Everything is made fresh, in small batches, every day.",
            "Locally sourced ingredients and materials wherever possible.",
            "A team that remembers your name and your order.",
        ],
        "cta_label": "Visit us",
    },
    "education": {
        "intro": [
            "{name} helps students build real skills, not just pass tests.",
            "{name} pairs small class sizes with instructors who actually teach.",
        ],
        "value_props": [
            "Flexible scheduling around school and work.",
            "Progress reports after every session.",
            "Small cohorts so no student gets lost in the crowd.",
        ],
        "cta_label": "Enroll now",
    },
    "generic": {
        "intro": [
            "{name} partners with clients to solve problems that actually move the needle.",
            "{name} has quietly built a reputation for showing up prepared.",
        ],
        "value_props": [
            "A dedicated point of contact from kickoff to delivery.",
            "Transparent timelines and no scope surprises.",
            "Work that's built to be handed off cleanly.",
        ],
        "cta_label": "Get in touch",
    },
}


def slugify(text: str) -> str:
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def chunked(seq: list, size: int) -> Iterator[list]:
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


# ── Tenant generation ───────────────────────────────────────────────────────────────────────────
def make_tenant(index: int, rng: random.Random, used_slugs: set[str]) -> dict[str, Any]:
    content_type = CONTENT_TYPES[index % len(CONTENT_TYPES)]
    vertical = VERTICAL_WORDS[content_type]
    prefix = rng.choice(NAME_PREFIXES)
    suffix = rng.choice(vertical["suffixes"])
    display_name = f"{prefix} {suffix}"

    base_slug = slugify(f"{prefix}-{suffix}")
    # Guard against collisions at scale (e.g. SEED_TENANTS=5000 far exceeds the name-bank size)
    # without cluttering the common case with numeric suffixes.
    slug = base_slug if base_slug not in used_slugs else f"{base_slug}-{index}"
    used_slugs.add(slug)

    return {
        "id": slug,
        "display_name": display_name,
        "domain": f"{slug}.example",
        "template": TEMPLATES[index % len(TEMPLATES)],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "content_type": content_type,  # kept for local content generation, not part of the
                                        # tenants collection's document shape (see upsert below)
    }


def page_specs_for(tenant: dict[str, Any]) -> list[dict[str, Any]]:
    """Slug/title pairs for every page a tenant gets. Home uses slug "home" (the web service
    maps request path "/" -> slug "home")."""
    vertical = VERTICAL_WORDS[tenant["content_type"]]
    specs = [{"slug": "home", "title": "Home", "is_home": True}]
    for slug, title in vertical["pages"]:
        specs.append({"slug": slug, "title": title, "is_home": False})
    return specs


# ── Content generation (direct mode) — must match ContentDocument in app/models.py exactly ─────
def make_content_doc(tenant: dict[str, Any], spec: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    content_type = tenant["content_type"]
    bank = COPY_BANK[content_type]
    name = tenant["display_name"]
    is_home = spec["is_home"]
    page_slug = spec["slug"]
    page_title = spec["title"]
    domain = tenant["domain"]

    intro = rng.choice(bank["intro"]).format(name=name)
    props = rng.sample(bank["value_props"], k=min(2, len(bank["value_props"])))

    sections = [
        {"heading": "Welcome" if is_home else page_title, "body": intro},
        {"heading": "Why choose us", "body": " ".join(props)},
    ]
    if is_home:
        sections.append(
            {
                "heading": "Get started",
                "body": (
                    f"Ready to work with {name}? Reach out today and we'll get back to you "
                    "within one business day."
                ),
            }
        )

    title = f"{name} — Home" if is_home else f"{page_title} | {name}"
    meta_description = f"{name}: {intro}"[:160]

    hero_image = None
    if is_home:
        hero_image = {
            "url_or_data": f"https://picsum.photos/seed/{tenant['id']}/1200/630",
            "alt": f"{name} hero image",
            "provider": "mock",
            "model": "mock-image-v1",
            "latency_ms": 120,
        }

    return {
        "_id": f"{domain}::{page_slug}",
        "domain": domain,
        "slug": page_slug,
        "tenant": tenant["id"],
        "content_type": content_type,
        "title": title,
        "meta_description": meta_description,
        "sections": sections,
        "cta": {"label": bank["cta_label"], "href": "/contact"},
        "hero_image": hero_image,
        "agent_key": AGENT_KEY,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def make_pages(tenant: dict[str, Any], rng_seed: Any) -> list[dict[str, Any]]:
    # Seeded per tenant id (not per run index) so reruns regenerate the same copy for the same
    # tenant even if N or ordering changes.
    rng = random.Random(f"{rng_seed}:content:{tenant['id']}")
    return [make_content_doc(tenant, spec, rng) for spec in page_specs_for(tenant)]


# ── Mongo I/O ────────────────────────────────────────────────────────────────────────────────
async def ensure_indexes(db) -> None:
    await db.content.create_index([("domain", 1), ("slug", 1)], unique=True, name="domain_slug_unique")
    await db.tenants.create_index([("domain", 1)], unique=True, name="domain_unique")


async def upsert_tenants(db, tenants: list[dict[str, Any]]) -> int:
    if not tenants:
        return 0
    ops = []
    for tenant in tenants:
        doc = {
            "_id": tenant["id"],
            "id": tenant["id"],
            "display_name": tenant["display_name"],
            "domain": tenant["domain"],
            "template": tenant["template"],
            "created_at": tenant["created_at"],
        }
        ops.append(ReplaceOne({"_id": doc["_id"]}, doc, upsert=True))
    await db.tenants.bulk_write(ops, ordered=False)
    return len(tenants)


async def seed_direct(db, tenants: list[dict[str, Any]], rng_seed: Any, batch_size: int = 500) -> int:
    docs: list[dict[str, Any]] = []
    for tenant in tenants:
        docs.extend(make_pages(tenant, rng_seed))

    written = 0
    for batch in chunked(docs, batch_size):
        ops = [ReplaceOne({"_id": doc["_id"]}, doc, upsert=True) for doc in batch]
        await db.content.bulk_write(ops, ordered=False)
        written += len(batch)
    return written


async def seed_pipeline(pipeline_url: str, tenants: list[dict[str, Any]], batch_size: int = 200) -> int:
    if httpx is None:  # pragma: no cover
        raise SystemExit("SEED_MODE=pipeline requires httpx: pip install -r scripts/requirements.txt")

    task_bodies: list[dict[str, Any]] = []
    for tenant in tenants:
        for spec in page_specs_for(tenant):
            task_bodies.append(
                {
                    "tenant": tenant["id"],
                    "task": "seo-article",
                    "input": {
                        # `title` + `keywords` are what the pipeline's inference/templates read.
                        "title": f"{spec['title']} — {tenant['display_name']}",
                        "keywords": [tenant["content_type"], spec["title"].lower()],
                        "business_name": tenant["display_name"],
                        "is_home": spec["is_home"],
                    },
                    "slug": spec["slug"],
                }
            )

    url = f"{pipeline_url.rstrip('/')}/tasks/bulk"
    submitted = 0
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            for batch in chunked(task_bodies, batch_size):
                resp = await client.post(url, json={"tasks": batch})
                resp.raise_for_status()
                submitted += len(batch)
    except httpx.ConnectError as exc:
        raise SystemExit(
            f"[seed] Could not reach the pipeline at {url}.\n"
            f"        Is it running? (e.g. `docker compose up pipeline`)\n"
            f"        Underlying error: {exc}"
        )
    except httpx.HTTPStatusError as exc:
        raise SystemExit(
            f"[seed] Pipeline rejected the bulk task request "
            f"({exc.response.status_code}): {exc.response.text[:300]}"
        )
    except httpx.TimeoutException as exc:
        raise SystemExit(f"[seed] Timed out talking to the pipeline at {url}: {exc}")

    return submitted


# ── CLI ─────────────────────────────────────────────────────────────────────────────────────────
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed ai-site-factory with fake tenants + content.")
    parser.add_argument(
        "--tenants", "-n", type=int, default=int(os.environ.get("SEED_TENANTS", "50")),
        help="number of tenants to generate (default: env SEED_TENANTS or 50)",
    )
    parser.add_argument(
        "--mode", choices=["direct", "pipeline"], default=os.environ.get("SEED_MODE", "direct"),
        help="direct: write content to Mongo now. pipeline: enqueue via the pipeline API.",
    )
    parser.add_argument(
        "--mongo-url", default=os.environ.get("MONGO_URL", "mongodb://root:root@mongo:27017"),
    )
    parser.add_argument("--mongo-db", default=os.environ.get("MONGO_DB", "factory"))
    parser.add_argument(
        "--pipeline-url", default=os.environ.get("PIPELINE_URL", "http://pipeline:8000"),
    )
    parser.add_argument(
        "--seed", default=os.environ.get("SEED_RANDOM_SEED", "20260702"),
        help="base seed for the deterministic RNG (same seed + tenant id -> same copy)",
    )
    return parser.parse_args()


async def run(args: argparse.Namespace) -> None:
    started = time.perf_counter()

    if args.tenants < 0:
        raise SystemExit("[seed] --tenants must be >= 0")

    print(f"[seed] generating {args.tenants} tenants (mode={args.mode}, seed={args.seed!r})")

    used_slugs: set[str] = set()
    tenants = [
        make_tenant(i, random.Random(f"{args.seed}:tenant:{i}"), used_slugs)
        for i in range(args.tenants)
    ]

    client = AsyncIOMotorClient(args.mongo_url)
    try:
        db = client[args.mongo_db]
        await ensure_indexes(db)
        tenants_written = await upsert_tenants(db, tenants)

        if args.mode == "direct":
            docs_written = await seed_direct(db, tenants, args.seed)
            elapsed = time.perf_counter() - started
            print(
                f"[seed] done: tenants={tenants_written} content_docs={docs_written} "
                f"elapsed={elapsed:.2f}s"
            )
        else:  # pipeline
            submitted = await seed_pipeline(args.pipeline_url, tenants)
            elapsed = time.perf_counter() - started
            print(
                f"[seed] done: tenants={tenants_written} tasks_submitted={submitted} "
                f"elapsed={elapsed:.2f}s"
            )
            print("[seed] content will land in Mongo once the pipeline's workers process the queue.")
    finally:
        client.close()


def main() -> None:
    args = parse_args()
    try:
        asyncio.run(run(args))
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - top-level safety net
        raise SystemExit(f"[seed] failed: {exc}")


if __name__ == "__main__":
    main()
