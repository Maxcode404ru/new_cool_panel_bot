import type { Metadata } from "next";
import Link from "next/link";
import { MapPin } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicPlans } from "@/lib/api";
import { buildPageMetadata } from "@/lib/seo";
import { aggregatePlanLocations } from "@/lib/public-plans";
import { PublicShell } from "@/components/public/public-shell";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.locations;
  const branding = await fetchPublicBranding();
  const plans = await fetchPublicPlans(lang).catch(() => null);
  const hasLocations = Boolean(plans && aggregatePlanLocations(plans).length > 0);
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/locations",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    robots: hasLocations ? { index: true, follow: true } : { index: false, follow: true },
  });
}

export default async function LocationsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.locations;
  const plans = await fetchPublicPlans(lang).catch(() => null);
  const locations = plans ? aggregatePlanLocations(plans) : [];

  return (
    <PublicShell>
      <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        {plans === null || locations.length === 0 ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.empty}</p>
        ) : (
          <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {locations.map((location) => (
              <Card key={location.name} className="h-full">
                <div className="flex items-start gap-3">
                  <MapPin size={18} className="mt-0.5 shrink-0 text-accent-bright" aria-hidden="true" />
                  <div className="min-w-0">
                    <h2 className="text-sm font-semibold">{location.name}</h2>
                    <p className="mt-1 text-xs text-muted-foreground">{t.plans_label}</p>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {location.planNames.map((planName) => (
                        <Badge key={planName} variant="muted">{planName}</Badge>
                      ))}
                    </div>
                  </div>
                </div>
              </Card>
            ))}
          </div>
        )}

        <div className="mt-10">
          <Link href="/pricing" className={buttonVariants({ variant: "primary", size: "lg" })}>
            {t.cta}
          </Link>
        </div>
      </section>
    </PublicShell>
  );
}
