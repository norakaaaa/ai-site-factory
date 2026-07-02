/**
 * Tenant routing middleware.
 *
 * Production request:  GET https://acme-plumbing.example/services/drain-cleaning
 *   → the `Host` header ("acme-plumbing.example") is the tenant's routing key.
 *
 * What this layer does (and deliberately does NOT do):
 *   • It extracts the routing key — from the real `Host`, or from a dev override —
 *     and forwards it downstream on the `x-tenant-key` request header.
 *   • It routes the base/demo host's root to the demo index.
 *   • It does NOT touch Mongo. Middleware runs on the Edge runtime, which can't open
 *     a Mongo TCP socket, and resolution needs to be *cached* anyway. So the actual
 *     Host → tenant/template lookup happens once, cached, in the Node server layer
 *     (lib/mongo.ts, called from the page). An unknown key becomes a 404 there via
 *     `notFound()`. Keeping the DB out of the Edge keeps this hop fast and portable.
 *
 * ── Local multi-domain demo ──────────────────────────────────────────────────
 * Real per-tenant Hosts don't exist on localhost, so a reviewer can force a tenant:
 *   • query param:  http://localhost:3000/?tenant=acme-plumbing
 *   • or header:    x-tenant: acme-plumbing
 * The value may be a tenant slug or a full domain; the resolver accepts either.
 * The demo index (/demo) links use the `?tenant=` form so you can hop between sites.
 */
import { NextResponse, type NextRequest } from "next/server";

// Hosts that serve the demo index rather than a tenant site. `localhost` family is
// always treated as base; set BASE_HOST to also treat a real apex domain as base.
const BASE_HOSTS = new Set(
  ["localhost", "127.0.0.1", "0.0.0.0", process.env.BASE_HOST]
    .filter(Boolean)
    .map((h) => (h as string).toLowerCase()),
);

function hostname(req: NextRequest): string {
  // Strip the port; prefer the forwarded host when behind a proxy/load balancer.
  const raw = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? "";
  return raw.split(":")[0].trim().toLowerCase();
}

export function middleware(req: NextRequest): NextResponse {
  const url = req.nextUrl;

  // Dev overrides win over Host so a reviewer on localhost can view any tenant.
  const override =
    url.searchParams.get("tenant")?.trim().toLowerCase() ||
    req.headers.get("x-tenant")?.trim().toLowerCase() ||
    "";

  const host = hostname(req);
  const isBaseHost = BASE_HOSTS.has(host);

  // Base host with no override → show the demo index (tenant switcher).
  if (!override && isBaseHost) {
    if (url.pathname === "/") {
      return NextResponse.rewrite(new URL("/demo", req.url));
    }
    // Other base-host paths carry no tenant; the page will 404 cleanly.
    return NextResponse.next();
  }

  // Otherwise this is a tenant request. Forward the routing key to the server layer.
  const tenantKey = override || host;
  const headers = new Headers(req.headers);
  headers.set("x-tenant-key", tenantKey);
  return NextResponse.next({ request: { headers } });
}

export const config = {
  // Run on page requests only; skip static assets and Next internals.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|robots.txt).*)"],
};
