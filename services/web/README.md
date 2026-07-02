# services/web

Multi-tenant SSR frontend. **One deployment serves many sites.** The read path is the
whole story: every page render is a single indexed, read-only Mongo lookup — no
generation on request, no writes.

## Tenant resolution flow

```
Request ──▶ middleware.ts                       ──▶ app/[[...slug]]/page.tsx
            reads Host (or ?tenant= dev override),    resolveTenant(key)  → tenants collection (cached)
            forwards it as x-tenant-key header        getContent(domain, slug) → content collection (indexed)
            base host with no override → /demo         missing tenant or doc → notFound()
                                                       else → render tenant.template
```

- **`middleware.ts`** does string routing only (Edge runtime, no DB): it turns the
  `Host` header into an `x-tenant-key`. Tenant resolution runs once, cached, in the
  Node server layer where the Mongo driver lives.
- **`lib/mongo.ts`** is **read-only** — it exposes only `getContent`, `resolveTenant`,
  and `listTenants`. There is no insert/update/upsert anywhere, and it connects with
  `MONGO_READONLY_URL` (a read-only Mongo user). Writes happen offline in the pipeline;
  adding sites adds documents, not load.
- **`templates/`** holds three first-party layouts (`standard`, `landing`, `article`)
  selected by `tenant.template`; per-content-type accents are data-driven.

## Local multi-domain demo

Real per-tenant Hosts don't exist on localhost, so force a tenant with either:

- `http://localhost:3000/?tenant=<slug-or-domain>`, or
- an `x-tenant: <slug-or-domain>` request header.

The demo index at `/` (localhost) lists seeded tenants with `?tenant=` links so you can
hop between generated sites. **Production uses real `Host`-based routing** (each tenant
has its own domain); set `BASE_HOST` to treat a real apex domain as the demo host.

## Run

```
npm install
npm run build && npm start        # http://localhost:3000
```

Env: `MONGO_READONLY_URL`, `MONGO_DB` (see repo `.env.example`). Content must already be
in Mongo — seed it via the pipeline first.
