import type { Metadata } from "next";
import Link from "next/link";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicPlans } from "@/lib/api";
import { buildPageMetadata } from "@/lib/seo";
import { absoluteSiteUrl, getSiteUrl } from "@/lib/site-url";
import { formatBytes } from "@/lib/format";
import { PublicShell } from "@/components/public/public-shell";
import { PublicPlanCard } from "@/components/public/public-plan-card";
import { JsonLd } from "@/components/public/json-ld";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.pricing;
  const branding = await fetchPublicBranding();
  const plans = await fetchPublicPlans(lang).catch(() => null);
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/pricing",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    robots: plans && plans.length > 0 ? { index: true, follow: true } : { index: false, follow: true },
  });
}

export default async function PricingPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.pricing;
  const branding = await fetchPublicBranding();
  const plans = await fetchPublicPlans(lang).catch(() => null);
  const catalog = plans ?? [];
  const pricingGridClass = catalog.length === 1
    ? "mx-auto mt-10 grid max-w-md grid-cols-1 gap-4"
    : catalog.length === 2
      ? "mx-auto mt-10 grid max-w-3xl grid-cols-1 gap-4 sm:grid-cols-2"
      : "mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3";

  const products = catalog.map((plan) => {
    const offers = plan.periods.length > 0
      ? plan.periods.map((period) => ({
        "@type": "Offer",
        price: period.price,
        priceCurrency: "RUB",
        availability: "https://schema.org/InStock",
        url: absoluteSiteUrl("/pricing"),
        eligibleDuration: {
          "@type": "QuantitativeValue",
          value: period.duration_days,
          unitCode: "DAY",
        },
      }))
      : [{
        "@type": "Offer",
        price: plan.price,
        priceCurrency: "RUB",
        availability: "https://schema.org/InStock",
        url: absoluteSiteUrl("/pricing"),
      }];
    return {
      "@type": "Product",
      name: plan.display_name ?? plan.name,
      description: [
        plan.traffic_limit_bytes === null ? t.unlimited : formatBytes(plan.traffic_limit_bytes),
        `${t.devices}: ${plan.device_limit}`,
      ].join(", "),
      brand: { "@type": "Brand", name: branding.name },
      offers,
    };
  });
  const itemList = {
    "@context": "https://schema.org",
    "@type": "ItemList",
    name: t.meta_title,
    url: getSiteUrl() + "/pricing",
    itemListElement: products.map((product, index) => ({
      "@type": "ListItem",
      position: index + 1,
      item: product,
    })),
  };

  return (
    <PublicShell>
      {products.length > 0 && <JsonLd data={itemList} />}

      <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        {plans === null ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.unavailable}</p>
        ) : catalog.length === 0 ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.empty}</p>
        ) : (
          <div className={pricingGridClass}>
            {catalog.map((plan) => (
              <PublicPlanCard key={plan.id} plan={plan} lang={lang} t={t} />
            ))}
          </div>
        )}

        <div className="mt-10 flex flex-col gap-3 rounded-xl border border-border/60 bg-muted/40 p-5 sm:flex-row sm:items-center sm:justify-between">
          <p className="max-w-2xl text-sm leading-relaxed text-muted-foreground">{t.payment_note}</p>
          <Link href="/" className={buttonVariants({ variant: "secondary", size: "sm", className: "shrink-0" })}>
            {t.back_home}
          </Link>
        </div>
      </section>
    </PublicShell>
  );
}
