import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicFaq, fetchPublicInformationVisibility } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { buildPageMetadata } from "@/lib/seo";
import { markdownToPlainText } from "@/lib/markdown-plain-text";
import { requireRequestSession } from "@/lib/require-session";
import { PublicShell } from "@/components/public/public-shell";
import { JsonLd } from "@/components/public/json-ld";
import { Card } from "@/components/ui/card";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.faq;
  const branding = await fetchPublicBranding();
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/faq",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    robots: { index: false, follow: false },
  });
}

export default async function FaqPage() {
  await requireRequestSession("/faq");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.faq;
  const [faq, visibility] = await Promise.all([
    fetchPublicFaq(lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);
  if (!visibility.faq) notFound();

  const faqSchema = faq && faq.length > 0
    ? {
      "@context": "https://schema.org",
      "@type": "FAQPage",
      mainEntity: faq.map((item) => ({
        "@type": "Question",
        name: item.question,
        acceptedAnswer: {
          "@type": "Answer",
          text: markdownToPlainText(item.answer),
        },
      })),
    }
    : null;

  return (
    <PublicShell>
      {faqSchema && <JsonLd data={faqSchema} />}
      <section className="mx-auto max-w-3xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        {faq === null ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.unavailable}</p>
        ) : faq.length === 0 ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.empty}</p>
        ) : (
          <div className="mt-10 space-y-3">
            {faq.map((item) => (
              <Card key={item.id} padding="sm">
                <h2 className="text-sm font-semibold">{item.question}</h2>
                <MarkdownContent className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  {item.answer}
                </MarkdownContent>
              </Card>
            ))}
          </div>
        )}

        <div className="mt-10 flex flex-col gap-3 sm:flex-row sm:items-center">
          <Link href={"/login?next=" + encodeURIComponent("/support")} className={buttonVariants({ variant: "primary", size: "sm" })}>
            {t.contact_cta}
          </Link>
          <Link href="/" className={buttonVariants({ variant: "secondary", size: "sm" })}>
            {t.back}
          </Link>
        </div>
      </section>
    </PublicShell>
  );
}
