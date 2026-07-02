# Spec 02 — Queue & Reliability Engineering

> This is the standout. Everything here is real, runnable, and tested. The README leads with it.

## Backing store: Redis

- **Main queue:** a Redis **Stream** `tasks:ready` consumed by a **consumer group** `workers`.
  Streams give per-message ack, a pending-entries list (PEL), and delivery counts for free — the
  right primitive for at-least-once with visibility.
- **Delay/backoff queue:** a Redis **sorted set** `tasks:delayed`, score = epoch-ms due time. A
  scheduler tick moves due entries back into `tasks:ready`.
- **Dead-letter queue:** a Redis Stream `tasks:dlq` (task payload + final error + attempt count +
  timestamps). Never auto-drained; inspected via an admin endpoint.
- **Idempotency:** `SET idem:{key} {task_id} NX EX <ttl>` on enqueue.

## Task lifecycle

```
queued → processing → (completed | failed)
                   ├── transient/ratelimit error → delayed → processing   (≤ MAX_RETRIES)
                   └── permanent error OR retries exhausted → dead-letter
```

Every transition is written to Postgres (`03`/`05`) so history/observability is durable even
though the live queue is in Redis.

## Idempotency

- Caller may send an `Idempotency-Key` (else the API derives one from a stable hash of the
  task payload). On enqueue, `SET NX`:
  - **new** → create task, enqueue, return `201 {task_id, status: queued}`.
  - **exists** → return the existing `task_id` and its current status (`200`), **do not** enqueue
    a duplicate. Safe to retry the HTTP call.
- Idempotency covers the *enqueue* boundary. Worker-side, writes to Mongo/Postgres are upserts
  keyed by `task_id` so a redelivery can't create duplicate content.

## Error classification

Classification happens at the provider boundary (Spec 01) and is mapped to a decision:

| Class            | Raised as                | Queue decision |
|------------------|--------------------------|----------------|
| Transient        | `TransientProviderError` | retry with backoff, up to `MAX_RETRIES` |
| Rate-limit       | `RateLimitError`         | retry with backoff; honor `retry_after` if present; own attempt budget |
| Permanent        | `PermanentProviderError` | **no retry** → straight to DLQ |
| Unknown/uncaught | any other `Exception`    | treated as transient once, then DLQ (fail-safe, logged loudly) |

A single `classify(exc) -> Decision` function is the one place this logic lives, unit-tested with
a table of cases.

## Retry with exponential backoff

```
delay_ms = min(BASE_MS * 2 ** (attempt - 1), MAX_BACKOFF_MS)
delay_ms = delay_ms * (1 + random_jitter(±JITTER_PCT))   # full-ish jitter to avoid thundering herd
# RateLimitError: delay_ms = max(delay_ms, retry_after_ms)
```

Defaults (env-tunable): `BASE_MS=500`, `MAX_BACKOFF_MS=30000`, `JITTER_PCT=0.2`, `MAX_RETRIES=5`.
`attempt` comes from the Stream's delivery count (authoritative), mirrored into Postgres.

## Worker pool

- N async workers (`WORKER_CONCURRENCY`, default 4) share one consumer group.
- Loop: `XREADGROUP` → mark `processing` → run agent → on success `XACK` + `XDEL` + write
  results; on failure classify → either schedule into `tasks:delayed` (and `XACK` the current
  delivery, re-adding a fresh entry with incremented attempt) or push to `tasks:dlq`.
- **Stale-message reaper:** a periodic `XAUTOCLAIM` reclaims messages whose worker died
  (idle > `CLAIM_IDLE_MS`), so a crash mid-task doesn't strand work. Reclaimed delivery count
  feeds the same retry/DLQ logic.

## Observability

- `GET /queue/stats` → ready depth, delayed depth, DLQ depth, in-flight (PEL size), per-status
  counts from Postgres, worker heartbeat ages.
- Periodic **queue-depth snapshots** written to Postgres for a time series.
- `GET /tasks/{id}` → full lifecycle (status, attempts, timings, agent_key, last error).
- `GET /dlq` and `POST /dlq/{id}/replay` → inspect and requeue dead-lettered tasks.

## Tests (must exist)

- `classify()` table test (every class + unknown).
- Backoff schedule is monotonic, capped, jittered within bounds.
- Idempotent enqueue: same key twice → one queue entry, same `task_id`.
- Transient failure retries then succeeds; permanent goes straight to DLQ; retries-exhausted → DLQ.
- Reaper reclaims a stale in-flight message.
- Redis-dependent tests use a real Redis (compose service) or `fakeredis`; pure logic tests need neither.
