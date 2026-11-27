import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { fetchNewsItem, informationMediaUrl } from "@/lib/api";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { LocalizedNewsTimestamp } from "@/components/information/localized-news-timestamp";
import { BoundaryHeader } from "@/components/layout/boundary-header";
import { PageFadeIn } from "@/components/cabinet/page-fade-in";
import { Card } from "@/components/ui/card";

interface NewsItemPageProps {
  params: Promise<{ id: string }>;
}

// Public — the notification bell's "broadcast" type deep-links here
// (see notifications-bell.tsx) whether or not the visitor is authenticated.
export default async function NewsItemPage({ params: paramsPromise }: NewsItemPageProps) {
  const lang = await getRequestLocale();
  const translations = getTranslations(lang);
  const t = translations.information;
  const { id } = await paramsPromise;
  const parsedId = Number(id);
  const item = Number.isInteger(parsedId) ? await fetchNewsItem(parsedId).catch(() => null) : null;

  return (
    <>
      <BoundaryHeader lang={lang} t={translations} />
      <PageFadeIn>
        <main className="min-h-screen px-6 pb-24 pt-20 lg:pb-12">
          <div className="max-w-2xl mx-auto">
            <Link
              href="/information?tab=news"
              className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors mb-4"
            >
              <ChevronLeft size={14} />
              {t.back_to_news}
            </Link>

            {item === null ? (
              <p className="text-sm text-muted-foreground">{t.unavailable}</p>
            ) : (
              <Card>
                {item.media_asset_id !== null && (
                  <div className="mb-4 flex h-96 w-full items-center justify-center overflow-hidden rounded-lg bg-background/40">
                    <img
                      src={informationMediaUrl(item.media_asset_id)}
                      alt=""
                      className="block h-full w-full object-contain object-center"
                    />
                  </div>
                )}
                {item.media_asset_id !== null && <div className="mb-4 border-t border-border/60" />}
                <MarkdownContent className="text-center text-sm leading-relaxed">{item.body_markdown}</MarkdownContent>
                <p className="mt-3 text-center text-xs text-muted-foreground">
                  <LocalizedNewsTimestamp iso={item.sent_at} />
                </p>
              </Card>
            )}
          </div>
        </main>
      </PageFadeIn>
    </>
  );
}
