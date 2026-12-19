import type { Metadata } from "next";
import Link from "next/link";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { buildPageMetadata } from "@/lib/seo";
import { absoluteSiteUrl, getSiteUrl } from "@/lib/site-url";
import { telegramBotUrl } from "@/lib/contact-links";
import { PublicShell } from "@/components/public/public-shell";
import { JsonLd } from "@/components/public/json-ld";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.about;
  const branding = await fetchPublicBranding();
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/about",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
  });
}

export default async function AboutPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.about;
  const branding = await fetchPublicBranding();
  const botUrl = telegramBotUrl();
  const organization = {
    "@context": "https://schema.org",
    "@type": "Organization",
    name: branding.name,
    url: getSiteUrl(),
    ...(botUrl ? { sameAs: [botUrl] } : {}),
    ...(branding.logo_url ? { logo: absoluteSiteUrl(branding.logo_url) } : {}),
  };

  return (
    <PublicShell>
      <JsonLd data={organization} />
      <section className="mx-auto max-w-4xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        <div className="mt-8 space-y-4">
          {t.paragraphs.map((paragraph) => (
            <p key={paragraph} className="text-sm leading-relaxed text-muted-foreground">{paragraph}</p>
          ))}
        </div>

        <h2 className="mt-12 text-2xl font-semibold tracking-tight">{t.principles_title}</h2>
        <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
          {t.principles.map((principle) => (
            <Card key={principle.title}>
              <h3 className="text-sm font-semibold">{principle.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{principle.description}</p>
            </Card>
          ))}
        </div>

        <div className="mt-10 flex flex-col gap-3 sm:flex-row">
          <Link href="/pricing" className={buttonVariants({ variant: "primary", size: "sm" })}>
            {t.cta}
          </Link>
          <Link href="/contacts" className={buttonVariants({ variant: "secondary", size: "sm" })}>
            {t.contacts_cta}
          </Link>
        </div>
      </section>
    </PublicShell>
  );
}
