# Spec 00 — Architecture Overview

> Reference spec for **ai-site-factory**. Written before implementation as the contract each
> component is built against. Public-safe: describes the system's own engineering only.

## One-line

A multi-tenant AI **content/website factory**: a backend bulk-generates SEO content via a
reliable async pipeline, writes it to MongoDB used as a **read-only content store**, and a
Next.js frontend does **domain-based tenant resolution** so one deployment serves thousands of
sites — each request is a single indexed lookup, so DB load stays near-flat as sites scale.

## The two things worth showing

1. **Reliability engineering on the async pipeline** — a Redis-backed job queue with
   retry-with-backoff, transient/permanent/rate-limit **error classification**, a **dead-letter
   queue**, and **idempotency**. Plus **signed webhook** callbacks with their own retry.
2. **The read-only-Mongo multi-tenant read pattern** — what keeps the serve path fast as tenant
   count grows: writes happen offline in the pipeline; the frontend only ever *reads*, one document
   per request, keyed by `(domain, slug)`. No per-request generation, no write contention.

## Services (all in `docker-compose.yml`)

| Service    | Tech              | Role |
|------------|-------------------|------|
| `pipeline` | FastAPI + asyncio | Generation API + worker pool. Owns the queue, providers, agents, webhooks. |
| `redis`    | Redis 7           | Job queue (Streams + consumer groups), delay queue, DLQ, idempotency keys. |
| `postgres` | Postgres 16       | Task history + observability (lifecycle, attempts, timings, metrics snapshots). |
| `mongo`    | MongoDB 7         | Read-only content store for generated sites. Written by pipeline, read by web. |
| `web`      | Next.js (App Rtr) | Multi-tenant SSR frontend. Host → tenant → Mongo read → template → HTML. |

No third-party CMS. A thin first-party FastAPI **admin/seed** surface (in `pipeline`) manages
tenants and bulk-enqueues generation tasks.

## Data flow (generation)

```
client / bulk endpoint
        │  POST /tasks  (or /tasks/bulk)   + Idempotency-Key
        ▼
  [pipeline API] ── dedup by idempotency key ──▶ enqueue to Redis Stream
        │                                              │
        │                                     [worker pool] XREADGROUP
        │                                              │
        │                          resolve agent {task}_{txt}_{img}_{ver}
        │                          infer content-type from input → template
        │                                              │
        │                              call providers (mock | real)
        │                    success │                 │ error → classify
        │                            ▼                 ▼
        │                 write content → Mongo   transient/ratelimit → backoff requeue
        │                 archive task  → Postgres permanent OR max-retries → DLQ
        │                            │
        │                            ▼
        └──────────────── signed webhook POST → tenant callback (own retry)
```

## Data flow (serve — the scale story)

```
GET https://acme-plumbing.example/services/drain-cleaning
        │ Host header
        ▼
 [web middleware] resolve Host → tenant/domain (cached)
        ▼
 fetch one Mongo doc  { domain, slug }  ── indexed, read-only ──▶ SSR with tenant template
```

Because the frontend never writes and never generates on-request, adding sites adds documents,
not load. This is the property the README leads with.

## Repo layout

```
services/pipeline/   FastAPI: api/ providers/ agents/ queue/ webhooks/ db/ models/ ; tests/
services/web/        Next.js: middleware.ts, app/, lib/mongo.ts, templates/
scripts/seed.py      seed N tenants + demo content into Mongo (dial up to demo scale)
docs/specs/          these specs
docs/diagrams/       architecture + reliability diagrams (mermaid/svg)
docker-compose.yml   full stack
.env.example         placeholders only
README.md            the product
```

## Component specs

- `01-providers.md` — multi-provider abstraction (text + image), mock default, agent keying.
- `02-queue-reliability.md` — the queue: streams, retry/backoff, error classes, DLQ, idempotency.
- `03-pipeline-agents.md` — worker loop, agent registry, content-type inference, templates.
- `04-webhooks.md` — signed callbacks + their retry.
- `05-data-and-multitenancy.md` — Postgres task history, Mongo content model, web tenant resolution.
