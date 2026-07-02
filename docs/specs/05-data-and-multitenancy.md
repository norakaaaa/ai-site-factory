# Spec 05 — Data Model & Multi-Tenant Frontend

## Postgres — task history & observability (source of truth for lifecycle)

`tenants`
- `id` (slug PK, e.g. `acme-plumbing`), `display_name`, `domain` (unique, e.g.
  `acme-plumbing.example`), `template` (which frontend template), `webhook_secret`,
  `callback_url` (nullable), `created_at`.

`tasks`
- `id` (uuid PK), `tenant` (fk), `task`, `agent_key`, `status`
  (`queued|processing|completed|failed`), `attempts`, `idempotency_key` (unique),
  `input` (jsonb), `slug`, `error` (jsonb: {class, message} nullable),
  `content_domain`, `content_slug` (nullable pointer into Mongo),
  `enqueued_at`, `started_at`, `finished_at`, timings derived.

`webhook_deliveries`
- `id`, `task_id` (fk), `attempt`, `status_code`, `outcome`
  (`delivered|retrying|failed`), `at`.

`queue_snapshots`
- `id`, `at`, `ready`, `delayed`, `dlq`, `in_flight`, per-status counts (jsonb). Time series for
  the observability panel/README chart.

Migrations: plain SQL in `db/migrations/` applied on startup (or Alembic if it reads cleaner).
Keep it legible — this is a showcase.

## MongoDB — read-only content store (the scale story)

Collection `content`, one document per page per tenant:

```json
{
  "_id": "acme-plumbing.example::services/drain-cleaning",
  "domain": "acme-plumbing.example",
  "slug": "services/drain-cleaning",
  "tenant": "acme-plumbing",
  "content_type": "local-services",
  "title": "…", "meta_description": "…",
  "sections": [ { "heading": "…", "body": "…" } ],
  "cta": { "label": "…", "href": "…" },
  "hero_image": { "url_or_data": "…", "alt": "…" },
  "agent_key": "seo-article_mock-text_mock-image_v1",
  "generated_at": "2026-07-02T10:00:00Z"
}
```

- **Index:** unique compound `{ domain: 1, slug: 1 }` (also the `_id` shape). Every frontend
  request is a single point lookup on this index → O(1)-ish, no scans, no writes.
- Written **only** by the pipeline (upsert keyed by `_id`). The web service opens Mongo
  **read-only**. This separation is the whole reason the read path stays flat under many sites.
- `tenants` mirror doc (or read tenant→domain from Postgres via a small cache): the web service
  needs `Host → tenant/template/domain` resolution without hitting Postgres per request. Ship a
  small `tenants` collection in Mongo too (domain-indexed) so web depends only on Mongo at runtime.

## Next.js multi-tenant frontend

- **`middleware.ts`**: read `Host` header → look up tenant by domain (cached, from Mongo
  `tenants`) → attach tenant/template context (header or rewrite). Unknown host → 404 tenant page.
- **Page render**: for `(domain, path)` fetch the `content` doc by `{domain, slug}` and SSR using
  the tenant's template. Missing doc → 404.
- **Templates**: a few first-party layouts selected per tenant (`template` field). Content-type
  drives section/CTA styling.
- **Read-only**: web has no write path to any store. Enforced by using a read-only Mongo user in
  compose and never importing a write client.

### Local multi-domain demo

Real Hosts aren't available on localhost, so the demo resolves tenant from either:
- a `?tenant=` / `Host` override in dev, or
- entries mapped to `localhost:PORT` with a tenant switcher on a demo index page,
so a reviewer can hop between generated sites. README documents the production DNS/Host story.

## Seeding for scale (`scripts/seed.py`)

- Creates `N` tenants (configurable, e.g. `SEED_TENANTS=50`) and bulk-enqueues generation tasks
  for each across clean content types, or writes content directly to Mongo for a fast large demo
  (`SEED_MODE=direct|pipeline`). Lets a reviewer dial `N` up to feel the "one deployment, many
  sites, flat DB load" property. README shows the query staying fast as `N` grows.
