import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ChevronLeft } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { buildPageMetadata } from "@/lib/seo";
import { absoluteSiteUrl, getSiteUrl } from "@/lib/site-url";
import { isPublicGuideSlug } from "@/lib/public-guides";
import { PublicShell } from "@/components/public/public-shell";
import { JsonLd } from "@/components/public/json-ld";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface GuidePageProps {
  params: Promise<{ slug: string }>;
}

export async function generateMetadata({ params }: GuidePageProps): Promise<Metadata> {
  const { slug } = await params;
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.guides;
  const branding = await fetchPublicBranding();
  if (!isPublicGuideSlug(slug)) return { title: t.meta_title };
  const guide = t.items[slug];
  return buildPageMetadata({
    title: guide.title,
    description: guide.description,
    path: `/guides/${slug}`,
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    type: "article",
  });
}

export default async function GuidePage({ params }: GuidePageProps) {
  const { slug } = await params;
  if (!isPublicGuideSlug(slug)) notFound();
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.guides;
  const branding = await fetchPublicBranding();
  const guide = t.items[slug];
  const article = {
    "@context": "https://schema.org",
    "@type": "TechArticle",
    headline: guide.title,
    description: guide.description,
    inLanguage: lang,
    mainEntityOfPage: absoluteSiteUrl(`/guides/${slug}`),
    author: { "@type": "Organization", name: branding.name, url: getSiteUrl() },
    publisher: { "@type": "Organization", name: branding.name, url: getSiteUrl() },
  };

  return (
    <PublicShell>
      <JsonLd data={article} />
      <article className="mx-auto max-w-3xl px-4 py-14 sm:px-6 sm:py-20">
        <Link href="/how-to-connect" className="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground">
          <ChevronLeft size={14} aria-hidden="true" />
          {t.back}
        </Link>
        <p className="mt-6 text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{guide.title}</h1>
        <p className="mt-4 text-sm leading-relaxed text-muted-foreground sm:text-base">{guide.intro}</p>

        <Card className="mt-8">
          <h2 className="text-base font-semibold">{t.title}</h2>
          <ol className="mt-5 space-y-4">
            {guide.steps.map((step, index) => (
              <li key={step} className="flex gap-3">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-accent/30 bg-accent/10 text-xs font-semibold text-accent-bright">
                  {index + 1}
                </span>
                <p className="text-sm leading-relaxed text-foreground">{step}</p>
              </li>
            ))}
          </ol>
        </Card>

        <p className="mt-6 border-l-2 border-accent-mid pl-4 text-sm leading-relaxed text-muted-foreground">{guide.note}</p>

        <div className="mt-8">
          <Link href="/pricing" className={buttonVariants({ variant: "primary", size: "sm" })}>
            {t.cta}
          </Link>
        </div>
      </article>
    </PublicShell>
  );
}
