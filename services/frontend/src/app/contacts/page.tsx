import type { Metadata } from "next";
import Link from "next/link";
import { LifeBuoy, Send } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { buildPageMetadata } from "@/lib/seo";
import { telegramBotUrl } from "@/lib/contact-links";
import { PublicShell } from "@/components/public/public-shell";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.contacts;
  const branding = await fetchPublicBranding();
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/contacts",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
  });
}

export default async function ContactsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.contacts;
  const botUrl = telegramBotUrl();

  return (
    <PublicShell>
      <section className="mx-auto max-w-4xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Card className="flex h-full flex-col">
            <LifeBuoy size={20} className="text-accent-bright" aria-hidden="true" />
            <h2 className="mt-4 text-base font-semibold">{t.support_title}</h2>
            <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{t.support_text}</p>
            <div className="mt-auto pt-5">
              <Link href={"/login?next=" + encodeURIComponent("/support")} className={buttonVariants({ variant: "primary", size: "sm", className: "w-full" })}>
                {t.cabinet_cta}
              </Link>
            </div>
          </Card>

          {botUrl && (
            <Card className="flex h-full flex-col">
              <Send size={20} className="text-accent-bright" aria-hidden="true" />
              <h2 className="mt-4 text-base font-semibold">{t.telegram_title}</h2>
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{t.telegram_text}</p>
              <div className="mt-auto pt-5">
                <a href={botUrl} target="_blank" rel="noopener noreferrer" className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full" })}>
                  {t.telegram_title}
                </a>
              </div>
            </Card>
          )}
        </div>

        <p className="mt-6 text-xs leading-relaxed text-muted-foreground">{t.note}</p>

        <div className="mt-8 flex flex-col gap-3 sm:flex-row">
          <Link href={"/login?next=" + encodeURIComponent("/support")} className={buttonVariants({ variant: "primary", size: "sm" })}>
            {t.cabinet_cta}
          </Link>
          <Link href="/documents" className={buttonVariants({ variant: "secondary", size: "sm" })}>
            {t.docs_cta}
          </Link>
        </div>
      </section>
    </PublicShell>
  );
}
