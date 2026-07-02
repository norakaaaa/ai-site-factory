/**
 * Template registry — first-party layouts selected per tenant by `tenant.template`.
 *
 * All layouts render the same read model (a ContentDoc); they differ only in
 * composition. Per-content-type styling (accent colour, spacing) is data-driven
 * via a `data-content-type` attribute the layouts set — see templates.module.css.
 */
import type { ComponentType } from "react";

import type { ContentDoc, TemplateName } from "@/lib/types";

import { ArticleTemplate } from "./ArticleTemplate";
import { LandingTemplate } from "./LandingTemplate";
import { StandardTemplate } from "./StandardTemplate";

export interface TemplateProps {
  doc: ContentDoc;
}

const REGISTRY: Record<TemplateName, ComponentType<TemplateProps>> = {
  standard: StandardTemplate,
  landing: LandingTemplate,
  article: ArticleTemplate,
};

/** Pick a layout by name, falling back to `standard` for unknown/missing values. */
export function selectTemplate(name: string | undefined): ComponentType<TemplateProps> {
  return REGISTRY[(name as TemplateName)] ?? StandardTemplate;
}
