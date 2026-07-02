# Spec 01 — Provider Abstraction & Agents

## Goal

One interface over many model providers (text + image), swappable by config, so the demo runs
with **zero API keys** (mock) and a real provider plugs in behind the same contract.

## Interfaces

```python
class TextProvider(Protocol):
    name: str
    async def generate_text(self, req: TextRequest) -> TextResult: ...

class ImageProvider(Protocol):
    name: str
    async def generate_image(self, req: ImageRequest) -> ImageResult: ...
```

- `TextRequest`: prompt, system, max_tokens, temperature, metadata.
- `TextResult`: text, token_usage, provider, model, latency_ms.
- `ImageRequest`: prompt, size, style. `ImageResult`: url_or_data, provider, model, latency_ms.

Providers raise **typed errors** (see `02`): `TransientProviderError`, `RateLimitError`,
`PermanentProviderError`. This is how the queue classifies failures — classification lives at the
provider boundary, not in string-matching later.

## Implementations

- **`MockTextProvider` / `MockImageProvider` (default)** — deterministic output derived from a
  hash of the request (so tests are stable), configurable simulated latency and a configurable
  **failure-injection** mode (`MOCK_FAIL_RATE`, `MOCK_FAIL_MODE=transient|ratelimit|permanent`)
  used to demo retries/DLQ live. No network, no keys.
- **`ClaudeTextProvider` (optional, real)** — thin adapter over the Anthropic Messages API,
  reading `ANTHROPIC_API_KEY` from env. Maps HTTP 429 → `RateLimitError`, 5xx/timeouts →
  `TransientProviderError`, 4xx (non-429) → `PermanentProviderError`. Only constructed when
  `TEXT_PROVIDER=claude`. **Never** required to run the demo.
- Image real-provider slot is defined but ships mock-only; README documents how to add one.

## Selection (config)

```
TEXT_PROVIDER=mock            # mock | claude
IMAGE_PROVIDER=mock           # mock
```

A `ProviderRegistry` builds the configured providers at startup. Adding a provider = implement the
Protocol + register a factory. Documented as an extension point.

## Agents

An **agent** binds a task to a provider set and a version:

```
agent_key = f"{task}_{text_model}_{image_model}_{version}"
# e.g.  "seo-article_mock-text_mock-image_v1"
```

The `AgentRegistry` maps `agent_key → AgentConfig` (prompt template family, provider handles,
generation params). The task payload names either an explicit `agent_key` or just a `task` +
lets the registry resolve the default agent for the current provider config. The resolved
`agent_key` is stored on every task record (Postgres) for reproducibility/observability.

## Content-type inference

Before prompting, the agent infers the **content industry** from the input (keywords/title):
`ecommerce | local-services | small-business | education | generic`. The detected type selects
the prompt template, the call-to-action style, and the image style. Inference is a small,
transparent keyword/heuristic classifier (documented, no external call) — extensible to an LLM
classifier behind the same function signature.
