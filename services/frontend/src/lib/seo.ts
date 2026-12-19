import type { Metadata } from "next";
import type { Locale } from "@/lib/i18n";
import { absoluteSiteUrl } from "@/lib/site-url";

interface PageMetadataInput {
  title: string;
  description: string;
  path: string;
  lang: Locale;
  siteName: string;
  imageUrl?: string | null;
  type?: "website" | "article";
  robots?: Metadata["robots"];
}

/** Shared metadata for canonical, indexable public pages. */
export function buildPageMetadata({
  title,
  description,
  path,
  lang,
  siteName,
  imageUrl,
  type = "website",
  robots = { index: true, follow: true },
}: PageMetadataInput): Metadata {
  const url = absoluteSiteUrl(path);
  const images = imageUrl ? [{ url: imageUrl, alt: siteName }] : undefined;

  return {
    title,
    description,
    alternates: { canonical: path },
    robots,
    openGraph: {
      title,
      description,
      url,
      siteName,
      locale: lang === "ru" ? "ru_RU" : "en_US",
      type,
      images,
    },
    twitter: {
      card: images ? "summary_large_image" : "summary",
      title,
      description,
      images,
    },
  };
}
