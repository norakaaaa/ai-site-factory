# ai-site-factory

**A multi-tenant AI content platform: a reliable async pipeline bulk-generates SEO websites,
writes them to a read-only content store, and one deployment serves thousands of sites — each
request a single indexed lookup.**

This repo is a from-scratch showcase of two pieces of engineering I care about: **reliability
work on an async job queue** (retries, error classification, dead-letter queue, idempotency,
signed webhooks) and a **multi-tenant read pattern** that stays flat under load as the number of
sites grows. It runs end-to-end with `docker compose up` and **no API keys** — a deterministic
mock provider stands in for the model calls, and a real provider drops in behind the same
interface.

> The read path is the point: writes happen offline in the pipeline, and the frontend only ever
> reads — one indexed document per request. So as the number of tenant sites grows, you add
> documents, not database load; the read path stays flat.

---

## Why it's built this way

Two design bets drive everything:

**1. Generation is unreliable, so treat it like a distributed system.** Model providers time out,
rate-limit, and occasionally fail permanently. The pipeline runs generation through a Redis-Streams
job queue that classifies every failure (transient / rate-limit / permanent), retries the
retryable ones with exponential backoff + jitter, dead-letters the rest, and never loses a task —
a crashed worker's in-flight task is reclaimed and retried. Callers don't block; they get a
**signed webhook** when a task finishes.

**2. Serving should be boring and flat.** All the intelligence is in the write path. The frontend
never generates on request and never writes. It resolves a tenant from the request `Host`, then
does one indexed MongoDB read keyed by `(domain, slug)`. That's the whole reason the read path
doesn't degrade as tenants scale from 50 to thousands.

## Architecture

```mermaid
flowchart LR
    client([client / bulk API]) -->|POST /tasks + Idempotency-Key| api[pipeline API]
    api -->|dedup, enqueue| redis[(Redis<br/>streams · delay · DLQ)]
    redis --> workers[worker pool]
    workers -->|infer type → prompt → providers| prov[providers<br/>mock · claude]
    workers -->|upsert content| mongo[(MongoDB<br/>read-only at serve)]
    workers -->|archive lifecycle| pg[(Postgres<br/>history · metrics)]
    workers -.->|signed webhook| client
    host([visitor]) -->|Host header| web[Next.js SSR]
    web -->|resolve tenant, one indexed read| mongo
```

More detail — including the task-lifecycle state machine and the retry/classify decision flow — is
in [`docs/diagrams/`](docs/diagrams/). The design specs each component was built against live in
[`docs/specs/`](docs/specs/).

## Quickstart

```bash
git clone <this-repo> && cd ai-site-factory
cp .env.example .env          # placeholders only; the demo needs no real keys
docker compose up --build     # redis, postgres, mongo, pipeline, web

# In another shell — seed tenants + content (dial the number up to feel the scale property):
docker compose exec pipeline python -c "print('pipeline is up')"
pip install -r scripts/requirements.txt
SEED_TENANTS=50 SEED_MODE=direct MONGO_URL=mongodb://root:root@localhost:27017 python scripts/seed.py
```

Then:

- **Frontend** — <http://localhost:3000/demo> lists the seeded tenants; each link opens that
  tenant's generated site (localhost uses a `?tenant=` override in place of real DNS).
- **API docs** — <http://localhost:8000/docs>
- **Queue observability** — <http://localhost:8000/queue/stats>
- **Dead-letter queue** — <http://localhost:8000/dlq>

### See the reliability layer work

Inject failures into the mock provider and watch retries, backoff, and the DLQ:

```bash
# 40% of generations fail transiently → they retry with backoff and eventually succeed
MOCK_FAIL_RATE=0.4 MOCK_FAIL_MODE=transient docker compose up -d pipeline
# permanent failures skip retries and land straight in the DLQ:
MOCK_FAIL_RATE=1.0 MOCK_FAIL_MODE=permanent docker compose up -d pipeline
curl localhost:8000/dlq | jq
```

## What's in the box

| Capability | Where | Notes |
|---|---|---|
| Multi-provider abstraction | `app/providers/` | Text + image behind one Protocol; mock default, Claude adapter optional. Agents keyed `{task}_{text}_{image}_{version}`. |
| Content-type inference | `app/agents/inference.py` | Input → industry (ecommerce / local-services / small-business / education / generic) → prompt, CTA, image style. |
| Reliable queue | `app/queue/` | Redis Streams + consumer group; delay queue for backoff; DLQ; idempotent enqueue; `XAUTOCLAIM` reaper for stranded tasks. |
| Error classification | `app/errors.py` | One `classify()` decision point: transient/rate-limit → retry, permanent → dead-letter. |
| Signed webhooks | `app/webhooks/` | HMAC-SHA256 over `timestamp.body`, replay protection, independent retry budget. Verifier ships for integrators. |
| Task history + metrics | `app/db/postgres.py` | Full lifecycle, attempts, timings, webhook deliveries, queue-depth snapshots. |
| Read-only content store | `app/db/mongo.py` | Pipeline writes; web reads via a separate read-only user. Point lookups on `(domain, slug)`. |
| Multi-tenant SSR | `services/web/` | `Host` → tenant → one Mongo read → template. Read-only; no write path exists. |
| Bulk operations | `POST /tasks/bulk` | Enqueue many generations at once, per-item idempotency. |

## Swapping in a real provider

The demo is mock-only so it's free and deterministic. To use a real model, set `TEXT_PROVIDER=claude`
and `ANTHROPIC_API_KEY=...` in `.env` — the `ClaudeTextProvider` implements the same `TextProvider`
Protocol, so nothing else changes. Adding another provider is: implement the Protocol, register a
factory in `app/providers/__init__.py`. Cloud deployers bring their own provider and keys.

## Tech stack & rationale

- **FastAPI + asyncio** — the pipeline is I/O-bound (provider calls, Redis, DB); async keeps the
  worker pool dense without threads.
- **Redis Streams** — consumer groups give at-least-once delivery, a pending-entries list, and
  `XAUTOCLAIM` for crash recovery, so the reliability layer isn't hand-rolled.
- **Postgres** for durable task history/observability; **MongoDB** for the content store because
  the serve path wants schemaless documents fetched by a single compound-indexed key.
- **Next.js (App Router)** for `Host`-based multi-tenant SSR from one deployment.

Deliberately leaner than a CMS-plus-microservices setup: five services, one language on the
backend, no admin CMS (a thin first-party admin API manages tenants instead).

## Layout

```
services/pipeline/   FastAPI pipeline: providers, agents, queue, webhooks, db, api  (+ tests/)
services/web/        Next.js multi-tenant SSR frontend (read-only Mongo)
scripts/seed.py      seed N tenants + content; mongo-init.js creates the read-only user
docs/specs/          the design specs each component was built against
docs/diagrams/       architecture + reliability diagrams (Mermaid)
docker-compose.yml   the whole stack
```

## Tests

**End-to-end** — boots the whole stack, drives a real generation flow, and asserts the system's
guarantees against live services (only needs Docker):

```bash
./scripts/e2e.sh          # health → generate → serve → webhook → DLQ+replay; tears down after
```

It checks: all stores healthy, every enqueued task reaches `completed`, one content doc per tenant
in Mongo, the frontend SSRs the generated page, a signed webhook is delivered for every task, and a
permanent error is classified → dead-lettered → replayed. Assertions are scoped to a per-run tenant
prefix so prior data can't skew them.

**Unit + integration:**

```bash
cd services/pipeline
pip install -e '.[dev]'
pytest                                             # pure unit tests (no services needed)
REDIS_TEST_URL=redis://localhost:6379/15 pytest    # + queue integration tests
```

Covered: error classification (table), backoff schedule (exponential, capped, jittered),
content-type inference, webhook signing (tamper/replay/wrong-secret), webhook delivery retry, and
the queue mechanics (idempotency, delayed promotion, DLQ + replay) against real Redis.

## About

Built by **Norrawed Setthiwong** — a marketing technologist who builds. 12+ years at the
intersection of marketing and engineering, now building AI products end to end (founder of
[KineticV](https://kineticv.ai), an AI chemistry tutor). This repo is a portfolio piece: a
multi-tenant AI content platform focused on the parts worth showing — the reliability engineering
and the scale pattern.

- GitHub: [@norakaaaa](https://github.com/norakaaaa) · Bangkok, Thailand

_Frozen showcase, not a maintained product. No warranty._
