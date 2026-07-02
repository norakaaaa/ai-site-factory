# Spec 04 — Signed Webhook Callbacks

## Why

The pipeline is async: callers don't block on generation. When a task reaches a terminal state
the pipeline **calls back** to the tenant's `callback_url` with a signed payload. Delivery has its
own reliability (independent of the generation queue).

## Payload

```json
{
  "event": "task.completed",           // task.completed | task.failed
  "task_id": "…",
  "tenant": "acme-plumbing",
  "agent_key": "seo-article_mock-text_mock-image_v1",
  "status": "completed",
  "slug": "services/drain-cleaning",
  "content_ref": { "domain": "acme-plumbing.example", "slug": "services/drain-cleaning" },
  "attempts": 2,
  "error": null,                       // populated on task.failed
  "timestamp": "2026-07-02T10:00:00Z"
}
```

## Signing (HMAC)

- Secret per tenant: `webhook_secret` (from tenant record; `.env.example` placeholder for the demo
  default). **Never** logged.
- Headers:
  - `X-Signature: sha256=<hex HMAC-SHA256(secret, f"{timestamp}.{raw_body}")>`
  - `X-Timestamp: <unix seconds>` (receiver rejects if skew > tolerance → replay protection)
  - `X-Task-Id`, `X-Event`
- A `verify_signature(secret, timestamp, body, header)` helper ships too, used by the demo
  receiver and documented for integrators. Constant-time compare.

## Delivery reliability

- POST with a short timeout. Retry on connection error / timeout / HTTP 5xx / 429 with the same
  exponential-backoff-with-jitter policy as the queue (own attempt budget `WEBHOOK_MAX_RETRIES`,
  default 4). HTTP 2xx = delivered; 4xx (non-429) = permanent, no retry (logged).
- Delivery attempts + final outcome recorded on the task record (Postgres) for observability.
- Webhook sending runs off the worker path (fire-and-track) so a slow receiver doesn't stall
  generation throughput.

## Demo receiver

A tiny endpoint (in `pipeline` or a small sidecar route) `POST /hooks/demo` that verifies the
signature and logs the event — so `docker compose up` shows the full loop end-to-end without any
external service. Used in the README demo/GIF.

## Tests

- Signature round-trip: `verify_signature` accepts a correctly signed body, rejects tampered body,
  rejects stale timestamp, rejects wrong secret.
- Delivery retries on 5xx then succeeds; gives up after max retries and records failure; 4xx is
  not retried.
