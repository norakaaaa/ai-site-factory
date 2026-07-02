import { cache } from "react";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import type { Metadata } from "next";

import { getContent, resolveTenant } from "@/lib/mongo";
import type { ContentDoc, TenantDoc } from "@/lib/types";
import { selectTemplate } from "@/templates";

// Always render on demand: the whole point is the per-request indexed Mongo read.
export const dynamic = "force-dynamic";

/** Request path `/` maps to this slug. Other paths map to the path minus its leading `/`. */
const HOME_SLUG = "home";

interface PageParams {
  slug?: string[];
}

interface PageData {
  tenant: TenantDoc;
  doc: ContentDoc;
}

/** Turn catch-all params into a content slug. */
function slugFromParams(params: PageParams): string {
  const path = (params.slug ?? []).join("/");
  return path === "" ? HOME_SLUG : path;
}

/**
 * Resolve tenant + content for one request slug.
 *
 * Wrapped in React's `cache()` (memoised per request, keyed by `slug`) so that
 * `generateMetadata` and the page component share a single pass — one tenant
 * resolution (itself cached in lib/mongo) plus one indexed content lookup, not two.
 */
const loadPage = cache(async (slug: string): Promise<PageData | null> => {
  // The routing key is set by middleware.ts from the Host (or a dev override).
  const tenantKey = (await headers()).get("x-tenant-key") ?? "";
  const tenant = await resolveTenant(tenantKey);
  if (!tenant) return null; // unknown host → 404 tenant page

  const doc = await getContent(tenant.domain, slug);
  if (!doc) return null; // missing content doc → 404

  return { tenant, doc };
});

export async function generateMetadata({
  params,
}: {
  params: Promise<PageParams>;
}): Promise<Metadata> {
  const data = await loadPage(slugFromParams(await params));
  if (!data) return { title: "Not found" };
  return {
    title: data.doc.title,
    description: data.doc.meta_description,
  };
}

export default async function TenantPage({
  params,
}: {
  params: Promise<PageParams>;
}) {
  const data = await loadPage(slugFromParams(await params));
  if (!data) notFound();

  const Template = selectTemplate(data.tenant.template);
  return <Template doc={data.doc} />;
}
