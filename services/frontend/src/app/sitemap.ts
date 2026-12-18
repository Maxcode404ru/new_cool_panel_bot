import type { MetadataRoute } from "next";
import { absoluteSiteUrl } from "@/lib/site-url";
import {
  fetchPublicDocuments,
  fetchPublicInformationVisibility,
  fetchPublicPlans,
} from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { PUBLIC_GUIDE_SLUGS } from "@/lib/public-guides";
import { aggregatePlanLocations } from "@/lib/public-plans";
import { publicDocumentPath } from "@/lib/public-documents";
import { DEFAULT_LOCALE } from "@/lib/i18n";

export const revalidate = 3600;

const STATIC_ROUTES = [
  "/",
  "/features",
  "/how-to-connect",
  "/about",
  "/contacts",
  "/terms",
  "/privacy",
] as const;

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const entries: MetadataRoute.Sitemap = STATIC_ROUTES.map((path) => ({
    url: absoluteSiteUrl(path),
  }));

  for (const slug of PUBLIC_GUIDE_SLUGS) {
    entries.push({ url: absoluteSiteUrl(`/guides/${slug}`) });
  }

  const [visibility, plans, documents] = await Promise.all([
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
    fetchPublicPlans(DEFAULT_LOCALE).catch(() => []),
    fetchPublicDocuments(DEFAULT_LOCALE).catch(() => []),
  ]);

  if (plans.length > 0) {
    entries.push({ url: absoluteSiteUrl("/pricing") });
    if (aggregatePlanLocations(plans).length > 0) {
      entries.push({ url: absoluteSiteUrl("/locations") });
    }
  }

  if (visibility.documents) {
    entries.push({ url: absoluteSiteUrl("/information") });
    if (documents.length > 0) {
      entries.push({ url: absoluteSiteUrl("/documents") });
      for (const document of documents) {
        const path = publicDocumentPath(document.slug);
        if (path === "/terms" || path === "/privacy") continue;
        entries.push({ url: absoluteSiteUrl(path) });
      }
    }
  }

  return entries;
}
