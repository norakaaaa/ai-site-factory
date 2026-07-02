/**
 * Read-only Mongo access layer — the whole read path of the multi-tenant frontend.
 *
 * ┌─ Design contract (docs/specs/00, 05) ───────────────────────────────────────┐
 * │ • The web service connects with a READ-ONLY Mongo user (MONGO_READONLY_URL). │
 * │ • This module exposes ONLY read helpers. There is intentionally no insert/   │
 * │   update/delete/upsert here, and nothing imports a write client. That's the  │
 * │   guarantee behind the "one deployment serves thousands of sites" story:     │
 * │   writes happen offline in the pipeline, the frontend only ever reads.       │
 * │ • Every page render is a single point lookup on the unique compound index    │
 * │   { domain, slug } — no scans, no writes, so DB load stays flat as N grows.  │
 * └─────────────────────────────────────────────────────────────────────────────┘
 */
import { MongoClient, type Db, type Collection } from "mongodb";

import type { ContentDoc, TenantDoc } from "./types";

const DB_NAME = process.env.MONGO_DB ?? "factory";

/** Tenant records change rarely; cache resolutions to avoid a lookup per request. */
const TENANT_TTL_MS = 60_000;
const NEGATIVE_TTL_MS = 10_000; // shorter TTL for "unknown host" so new tenants appear fast

// ── Cached client ────────────────────────────────────────────────────────────
// A MongoClient owns a connection pool and must be reused across requests. In dev
// the module is re-evaluated on every HMR edit, so we stash the promise on
// globalThis to avoid leaking pools; in prod the module-level cache is enough.
declare global {
  // eslint-disable-next-line no-var
  var __webMongoClient: Promise<MongoClient> | undefined;
}

function clientPromise(): Promise<MongoClient> {
  const uri = process.env.MONGO_READONLY_URL;
  if (!uri) {
    throw new Error("MONGO_READONLY_URL is not set — the web service needs a read-only Mongo URL.");
  }
  if (!global.__webMongoClient) {
    // A generous pool: reads are cheap and short, and one deployment fronts many sites.
    global.__webMongoClient = new MongoClient(uri, { maxPoolSize: 20 }).connect();
  }
  return global.__webMongoClient;
}

async function db(): Promise<Db> {
  return (await clientPromise()).db(DB_NAME);
}

async function contentCollection(): Promise<Collection<ContentDoc>> {
  return (await db()).collection<ContentDoc>("content");
}

async function tenantsCollection(): Promise<Collection<TenantDoc>> {
  return (await db()).collection<TenantDoc>("tenants");
}

// ── Content reads (the per-request indexed lookup — the star of the story) ─────

/**
 * Fetch one page. Single point lookup on the unique compound index { domain, slug }.
 * Not cached: this *is* the O(1)-ish read the architecture is built around.
 */
export async function getContent(domain: string, slug: string): Promise<ContentDoc | null> {
  const col = await contentCollection();
  return col.findOne({ domain, slug });
}

// ── Tenant resolution (cached: Host/override → tenant/template/domain) ─────────

type CacheEntry = { value: TenantDoc | null; expiresAt: number };
const tenantCache = new Map<string, CacheEntry>();

function cacheGet(key: string): TenantDoc | null | undefined {
  const hit = tenantCache.get(key);
  if (!hit) return undefined;
  if (Date.now() > hit.expiresAt) {
    tenantCache.delete(key);
    return undefined;
  }
  return hit.value;
}

function cacheSet(key: string, value: TenantDoc | null): void {
  tenantCache.set(key, {
    value,
    expiresAt: Date.now() + (value ? TENANT_TTL_MS : NEGATIVE_TTL_MS),
  });
}

/**
 * Resolve a tenant from a routing key.
 *
 * `key` is either a domain (production Host, e.g. "acme-plumbing.example") or a
 * tenant slug (the `?tenant=` dev override, e.g. "acme-plumbing"). We match on
 * either so both paths funnel through one cached lookup. `domain` is unique-indexed;
 * `id` is the primary key — both are point lookups.
 */
export async function resolveTenant(key: string): Promise<TenantDoc | null> {
  const normalized = key.trim().toLowerCase();
  if (!normalized) return null;

  const cached = cacheGet(normalized);
  if (cached !== undefined) return cached;

  const col = await tenantsCollection();
  const tenant = await col.findOne({ $or: [{ domain: normalized }, { id: normalized }] });
  cacheSet(normalized, tenant);
  return tenant;
}

export async function getTenantByDomain(domain: string): Promise<TenantDoc | null> {
  return resolveTenant(domain);
}

/** For the demo index only — lists seeded tenants so a reviewer can hop between sites. */
export async function listTenants(limit = 100): Promise<TenantDoc[]> {
  const col = await tenantsCollection();
  return col.find({}, { sort: { display_name: 1 }, limit }).toArray();
}
