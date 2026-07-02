# Reliability diagrams

Companion diagrams for [`docs/specs/02-queue-reliability.md`](../specs/02-queue-reliability.md) —
the queue engineering the README leads with.

## Task lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: enqueue (idempotency key checked, SET NX)
    queued --> processing: worker XREADGROUP
    processing --> completed: provider call succeeds<br/>write Mongo + Postgres, fire webhook
    processing --> delayed: transient / rate-limit error<br/>(attempts < MAX_RETRIES)
    delayed --> queued: scheduler tick moves due entries<br/>from tasks:delayed back to tasks:ready
    processing --> dead_letter: permanent error<br/>OR retries exhausted
    processing --> processing: stale message reclaimed by<br/>XAUTOCLAIM reaper (idle > CLAIM_IDLE_MS)
    completed --> [*]
    dead_letter --> [*]: inspected via GET /dlq
    dead_letter --> queued: POST /dlq/{id}/replay (manual)
```

Every transition above is also written to Postgres, so lifecycle history survives even though the
live queue itself lives in Redis.

## Error classification & backoff decision

```mermaid
flowchart TD
    A["Provider call raises"] --> B["classify(exc)"]
    B --> C{Exception type}

    C -- TransientProviderError --> D{attempts < MAX_RETRIES?}
    C -- RateLimitError --> E{attempts < MAX_RETRIES?}
    C -- PermanentProviderError --> F["No retry -> straight to DLQ"]
    C -- "Unknown / uncaught Exception" --> G{Already retried once<br/>as fail-safe?}

    D -- yes --> H["Schedule into tasks:delayed"]
    D -- no --> F
    E -- yes --> I["delay_ms = max(backoff, retry_after_ms)"]
    E -- no --> F
    I --> H
    G -- no --> H
    G -- yes --> F

    H --> J["delay_ms = min(BASE_MS * 2^(attempt-1), MAX_BACKOFF_MS)<br/>delay_ms *= (1 ± JITTER_PCT jitter)"]
    J --> K["Moved to tasks:ready<br/>once due (scheduler tick)"]
```

Defaults (env-tunable): `BASE_MS=500`, `MAX_BACKOFF_MS=30000`, `JITTER_PCT=0.2`, `MAX_RETRIES=5`.
`attempt` is read from the Redis Stream's delivery count (authoritative) and mirrored into
Postgres for observability.
