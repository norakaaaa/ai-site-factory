# Spec 03 — Pipeline, Agents & Generation

## API surface (FastAPI)

| Method / path            | Purpose |
|--------------------------|---------|
| `POST /tasks`            | Enqueue one generation task. Accepts `Idempotency-Key`. |
| `POST /tasks/bulk`       | Enqueue many (the "bulk ops" capability). Body: `{tasks: [...]}`, per-item idempotency. |
| `GET  /tasks/{id}`       | Task lifecycle + result pointer. |
| `GET  /queue/stats`      | Queue/worker observability (Spec 02). |
| `GET  /dlq`, `POST /dlq/{id}/replay` | Dead-letter inspection + replay. |
| `POST /admin/tenants`, `GET /admin/tenants` | Thin admin (replaces the CMS): manage tenants. |
| `GET  /healthz`          | Liveness (Redis/PG/Mongo pings). |

Task request shape:

```json
{
  "tenant": "acme-plumbing",
  "task": "seo-article",
  "agent_key": null,                  // optional; registry resolves default if null
  "input": { "title": "Drain cleaning in Denver", "keywords": ["drain","denver"] },
  "slug": "services/drain-cleaning",  // where the content will live for this tenant
  "callback_url": "https://.../hooks/generated"   // optional signed webhook target
}
```

## Worker → agent flow

1. Worker pulls a task (Spec 02) and marks it `processing`.
2. Resolve `agent_key` via `AgentRegistry` (explicit or default-for-config).
3. **Infer content-type** from `input` (Spec 01) → pick prompt template + CTA + image style.
4. Build the text prompt from the template family; call `TextProvider`.
5. Optionally call `ImageProvider` for a hero image (per agent config).
6. Assemble a **content document** (Spec 05) and **upsert** to Mongo keyed by `(domain, slug)`.
7. Archive the task result to Postgres; emit a **signed webhook** (Spec 04) if `callback_url` set.
8. `XACK`/`XDEL` the delivery.

Any exception → provider-typed → classified → retry/DLQ (Spec 02). Steps 6–7 are idempotent
upserts keyed by `task_id`/`(domain,slug)` so redelivery is safe.

## Agent registry

- Config-driven map `agent_key → AgentConfig`:
  - `task` (e.g. `seo-article`, `product-page`, `landing`)
  - `text_provider` / `image_provider` handles
  - `prompt_template_family`
  - generation params (max_tokens, temperature, image size/style)
  - `version`
- Ships with a small set of mock-backed agents so the demo has variety across content
  types (local-services, small-business, ecommerce, education, generic).

## Prompt templates

- Templates are first-party, written from scratch, parameterised by inferred content-type.
- Each produces: page `title`, `meta_description`, body sections, and a CTA appropriate to the
  industry. Kept in `agents/templates/` as plain, readable template functions/strings.
- Real-provider prompts and mock outputs share the same template inputs, so switching providers
  changes quality/cost, not shape.

## Content-type inference detail

`infer_content_type(input) -> ContentType`:
- Normalises title+keywords, matches against small keyword sets per industry, returns best match
  or `generic`. Deterministic, unit-tested, documented as swappable for an LLM classifier.
