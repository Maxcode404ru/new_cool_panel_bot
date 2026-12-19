import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchNews, fetchPublicInformationVisibility } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { buildPageMetadata } from "@/lib/seo";
import { markdownExcerpt, markdownTitle } from "@/lib/markdown-plain-text";
import { requireRequestSession } from "@/lib/require-session";
import { PublicShell } from "@/components/public/public-shell";
import { Card } from "@/components/ui/card";
import { LocalizedNewsTimestamp } from "@/components/information/localized-news-timestamp";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.news;
  const branding = await fetchPublicBranding();
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/news",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    robots: { index: false, follow: false },
  });
}

export default async function NewsPage() {
  await requireRequestSession("/news");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.news;
  const [news, visibility] = await Promise.all([
    fetchNews(1, 20).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);
  if (!visibility.news) notFound();

  return (
    <PublicShell>
      <section className="mx-auto max-w-3xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        {news === null ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.unavailable}</p>
        ) : news.length === 0 ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.empty}</p>
        ) : (
          <div className="mt-10 space-y-3">
            {news.map((item) => (
              <Card key={item.id} padding="sm">
                <h2 className="text-sm font-semibold">{markdownTitle(item.body_markdown, t.title, 100)}</h2>
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  {markdownExcerpt(item.body_markdown, "")}
                </p>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <p className="text-xs text-muted-foreground">
                    <LocalizedNewsTimestamp iso={item.sent_at} />
                  </p>
                  <Link href={`/news/${item.id}`} className={buttonVariants({ variant: "secondary", size: "xs" })}>
                    {t.read}
                  </Link>
                </div>
              </Card>
            ))}
          </div>
        )}

        <div className="mt-10">
          <Link href="/" className={buttonVariants({ variant: "secondary", size: "sm" })}>
            {t.back}
          </Link>
        </div>
      </section>
    </PublicShell>
  );
}
