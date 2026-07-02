-- Task history & observability. Applied on pipeline startup (idempotent).

CREATE TABLE IF NOT EXISTS tenants (
    id             TEXT PRIMARY KEY,             -- slug, e.g. 'acme-plumbing'
    display_name   TEXT NOT NULL,
    domain         TEXT UNIQUE NOT NULL,         -- e.g. 'acme-plumbing.example'
    template       TEXT NOT NULL DEFAULT 'standard',
    webhook_secret TEXT NOT NULL DEFAULT 'change-me-in-real-deployments',
    callback_url   TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tasks (
    id               UUID PRIMARY KEY,
    tenant           TEXT NOT NULL,
    task             TEXT NOT NULL,
    agent_key        TEXT,
    status           TEXT NOT NULL DEFAULT 'queued',   -- queued|processing|completed|failed
    attempts         INT  NOT NULL DEFAULT 0,
    idempotency_key  TEXT UNIQUE NOT NULL,
    input            JSONB NOT NULL DEFAULT '{}'::jsonb,
    slug             TEXT NOT NULL,
    callback_url     TEXT,
    error            JSONB,                            -- {class, message} when failed
    content_domain   TEXT,
    content_slug     TEXT,
    enqueued_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at       TIMESTAMPTZ,
    finished_at      TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS tasks_status_idx ON tasks (status);
CREATE INDEX IF NOT EXISTS tasks_tenant_idx ON tasks (tenant);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id           BIGSERIAL PRIMARY KEY,
    task_id      UUID NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
    attempt      INT NOT NULL,
    status_code  INT,
    outcome      TEXT NOT NULL,                        -- delivered|retrying|failed
    at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS webhook_deliveries_task_idx ON webhook_deliveries (task_id);

CREATE TABLE IF NOT EXISTS queue_snapshots (
    id         BIGSERIAL PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    ready      INT NOT NULL,
    delayed    INT NOT NULL,
    dlq        INT NOT NULL,
    in_flight  INT NOT NULL,
    counts     JSONB NOT NULL DEFAULT '{}'::jsonb      -- per-status counts
);
