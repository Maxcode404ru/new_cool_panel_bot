import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ChevronLeft } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchNewsItem, fetchPublicInformationVisibility, informationMediaUrl } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { buildPageMetadata } from "@/lib/seo";
import { absoluteSiteUrl } from "@/lib/site-url";
import { markdownExcerpt, markdownTitle } from "@/lib/markdown-plain-text";
import { parsePositiveIntegerId } from "@/lib/route-params";
import { getRequestSession, requireRequestSession } from "@/lib/require-session";
import { PublicShell } from "@/components/public/public-shell";
import { JsonLd } from "@/components/public/json-ld";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { LocalizedNewsTimestamp } from "@/components/information/localized-news-timestamp";
import { buttonVariants } from "@/components/ui/button-variants";
import { Card } from "@/components/ui/card";

interface NewsItemPageProps {
  params: Promise<{ id: string }>;
}

async function loadNewsItem(idParam: string) {
  const id = parsePositiveIntegerId(idParam);
  if (id === null) return null;
  const [item, visibility] = await Promise.all([
    fetchNewsItem(id).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);
  return item && visibility.news ? item : null;
}

export async function generateMetadata({ params }: NewsItemPageProps): Promise<Metadata> {
  const { id } = await params;
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.news;
  const branding = await fetchPublicBranding();
  const session = await getRequestSession();
  const item = session ? await loadNewsItem(id) : null;
  if (!item) return { title: t.meta_title, robots: { index: false, follow: false } };
  return buildPageMetadata({
    title: markdownTitle(item.body_markdown, t.title, 100),
    description: markdownExcerpt(item.body_markdown, t.meta_description),
    path: `/news/${item.id}`,
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    type: "article",
    robots: { index: false, follow: false },
  });
}

export default async function NewsItemPage({ params }: NewsItemPageProps) {
  const { id } = await params;
  if (parsePositiveIntegerId(id) === null) notFound();
  await requireRequestSession(`/news/${id}`);
  const item = await loadNewsItem(id);
  if (!item) notFound();
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.news;
  const branding = await fetchPublicBranding();
  const title = markdownTitle(item.body_markdown, t.title, 100);
  const image = item.media_asset_id !== null ? absoluteSiteUrl(informationMediaUrl(item.media_asset_id)) : undefined;
  const article = {
    "@context": "https://schema.org",
    "@type": "Article",
    headline: title,
    description: markdownExcerpt(item.body_markdown, t.meta_description),
    datePublished: item.sent_at,
    dateModified: item.sent_at,
    inLanguage: lang,
    mainEntityOfPage: absoluteSiteUrl(`/news/${item.id}`),
    image,
    author: { "@type": "Organization", name: branding.name },
    publisher: { "@type": "Organization", name: branding.name },
  };

  return (
    <PublicShell>
      <JsonLd data={article} />
      <article className="mx-auto max-w-2xl px-4 py-14 sm:px-6 sm:py-20">
        <Link href="/news" className="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground">
          <ChevronLeft size={14} aria-hidden="true" />
          {t.back}
        </Link>
        <p className="mt-6 text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{title}</h1>
        <p className="mt-3 text-xs text-muted-foreground">
          {t.published}: <LocalizedNewsTimestamp iso={item.sent_at} />
        </p>

        <Card className="mt-8">
          {item.media_asset_id !== null && (
            <div className="mb-5 flex max-h-96 w-full items-center justify-center overflow-hidden rounded-lg bg-background/40">
              <img
                src={informationMediaUrl(item.media_asset_id)}
                alt=""
                className="block h-full w-full object-contain object-center"
              />
            </div>
          )}
          <MarkdownContent className="text-sm leading-relaxed">{item.body_markdown}</MarkdownContent>
        </Card>

        <div className="mt-8">
          <Link href="/news" className={buttonVariants({ variant: "secondary", size: "sm" })}>
            {t.back}
          </Link>
        </div>
      </article>
    </PublicShell>
  );
}
