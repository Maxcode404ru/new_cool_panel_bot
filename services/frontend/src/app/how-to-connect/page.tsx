import type { Metadata } from "next";
import Link from "next/link";
import { Smartphone } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { buildPageMetadata } from "@/lib/seo";
import { PUBLIC_GUIDE_SLUGS } from "@/lib/public-guides";
import { PublicShell } from "@/components/public/public-shell";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.guides;
  const branding = await fetchPublicBranding();
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/how-to-connect",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
  });
}

export default async function HowToConnectPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.guides;

  return (
    <PublicShell>
      <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {PUBLIC_GUIDE_SLUGS.map((slug) => {
            const guide = t.items[slug];
            return (
              <Card key={slug} className="flex h-full flex-col">
                <Smartphone size={20} className="text-accent-bright" aria-hidden="true" />
                <h2 className="mt-4 text-sm font-semibold">{guide.title}</h2>
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{guide.description}</p>
                <div className="mt-auto pt-5">
                  <Link href={`/guides/${slug}`} className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full" })}>
                    {t.read}
                  </Link>
                </div>
              </Card>
            );
          })}
        </div>
      </section>
    </PublicShell>
  );
}
