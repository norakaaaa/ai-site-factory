# Architecture diagrams

Companion diagrams for [`docs/specs/00-architecture.md`](../specs/00-architecture.md), rendered
in [Mermaid](https://mermaid.js.org/) (GitHub renders these natively).

## Service topology

```mermaid
flowchart LR
    Client([client / bulk caller])
    Browser([visitor browser])

    subgraph Pipeline["pipeline (FastAPI + asyncio)"]
        API["API: /tasks, /tasks/bulk,<br/>/dlq, /queue/stats"]
        Workers[Worker pool]
    end

    Redis[("Redis 7<br/>Streams + delayed ZSET + DLQ")]
    Postgres[("Postgres 16<br/>task history + snapshots")]
    Mongo[("MongoDB 7<br/>content + tenants<br/>(read-only for web)")]
    Web["web (Next.js, App Router)<br/>multi-tenant SSR"]

    Client -- "POST /tasks(/bulk)<br/>+ Idempotency-Key" --> API
    API -- enqueue --> Redis
    Workers -- "XREADGROUP / XACK / XAUTOCLAIM" --> Redis
    Workers -- "task lifecycle rows" --> Postgres
    Workers -- "upsert content (write)" --> Mongo
    Browser -- "Host: acme-plumbing.example" --> Web
    Web -- "read-only, {domain, slug} lookup" --> Mongo
```

## Data flow — generation

```mermaid
flowchart TD
    A["POST /tasks or /tasks/bulk<br/>+ Idempotency-Key"] --> B{Idempotency key<br/>already seen?}
    B -- yes --> B1["Return existing task_id + status<br/>(200, no duplicate enqueue)"]
    B -- no --> C["Create task record, enqueue<br/>to Redis Stream tasks:ready<br/>(201 queued)"]
    C --> D["Worker XREADGROUP"]
    D --> E["Resolve agent key<br/>{task}_{txt}_{img}_{ver}"]
    E --> F["Infer content-type from input<br/>-> pick template"]
    F --> G["Call providers (text + image)<br/>mock or real"]
    G -- success --> H["Write ContentDocument to Mongo<br/>upsert by domain::slug"]
    H --> I["Archive task to Postgres"]
    I --> J["Signed webhook POST<br/>to tenant callback_url (own retry)"]
    G -- error --> K["classify(exc)"]
    K -- "transient / rate-limit" --> L["Backoff + requeue via tasks:delayed<br/>(up to MAX_RETRIES)"]
    L --> D
    K -- "permanent / retries exhausted" --> M["Dead-letter queue (tasks:dlq)"]
```

## Data flow — serve (the scale story)

```mermaid
flowchart TD
    A["GET https://acme-plumbing.example/services/drain-cleaning"] --> B["web middleware:<br/>read Host header"]
    B --> C["Resolve tenant by domain<br/>(Mongo tenants collection, cached)"]
    C --> D{Known host?}
    D -- no --> E["404 tenant page"]
    D -- yes --> F["Fetch one content doc<br/>{domain, slug} — indexed, read-only"]
    F --> G{Doc found?}
    G -- no --> H["404 page"]
    G -- yes --> I["SSR with tenant's template"]
```

Because the frontend never writes and never generates on-request, adding sites adds Mongo
documents, not read-path load — every request stays a single indexed point lookup no matter how
many tenants exist. This is the property `scripts/seed.py` lets a reviewer dial up and feel.
