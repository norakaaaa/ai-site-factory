/**
 * Shared read-model types.
 *
 * These mirror the documents the pipeline writes to Mongo (see docs/specs/05).
 * The web service only ever *reads* these shapes — it has no write model.
 */

/** Clean verticals only. Drives per-content-type styling in the templates. */
export type ContentType =
  | "ecommerce"
  | "local-services"
  | "small-business"
  | "education"
  | "generic";

export interface ContentSection {
  heading: string;
  body: string;
}

export interface CallToAction {
  label: string;
  href: string;
}

/**
 * The pipeline stores the full image-provider result here; the frontend only
 * needs `url_or_data` + `alt`, so the rest is optional and ignored on read.
 */
export interface HeroImage {
  url_or_data: string;
  alt?: string;
  [extra: string]: unknown;
}

/**
 * A `content` document — one page for one tenant.
 * `_id` is `"{domain}::{slug}"`; the unique compound index is `{ domain, slug }`.
 */
export interface ContentDoc {
  _id: string;
  domain: string;
  slug: string;
  tenant: string;
  content_type: ContentType;
  title: string;
  meta_description: string;
  sections: ContentSection[];
  cta: CallToAction;
  hero_image: HeroImage | null;
  agent_key: string;
  generated_at: string;
}

/** Which first-party layout renders a tenant's pages (see templates/index.ts). */
export type TemplateName = "standard" | "landing" | "article";

/**
 * A `tenants` document — the routing/mirror record the web service reads so it
 * depends only on Mongo at runtime (no Postgres, no secrets). Note there is no
 * `webhook_secret` here: that lives in Postgres and never reaches the frontend.
 */
export interface TenantDoc {
  id: string; // slug, e.g. "acme-plumbing"
  display_name: string;
  domain: string; // unique, indexed, e.g. "acme-plumbing.example"
  template: TemplateName;
  created_at: string;
}
