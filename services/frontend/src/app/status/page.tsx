import type { Metadata } from "next";
import Link from "next/link";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicMaintenance } from "@/lib/api";
import { buildPageMetadata } from "@/lib/seo";
import { formatDateTime } from "@/lib/format";
import { PublicShell } from "@/components/public/public-shell";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.status;
  const branding = await fetchPublicBranding();
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/status",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    robots: { index: false, follow: true },
  });
}

export default async function StatusPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.status;
  const maintenance = await fetchPublicMaintenance(lang).catch(() => null);
  const active = maintenance?.active === true;

  return (
    <PublicShell>
      <section className="mx-auto max-w-2xl px-4 py-14 sm:px-6 sm:py-20">
        <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        <Card className="mt-8">
          <div className="flex items-center gap-3">
            <span className={`h-2 w-2 rounded-full ${active ? "bg-amber-500" : maintenance ? "bg-green-500" : "bg-border"}`} aria-hidden="true" />
            <p className="text-sm font-semibold">
              {maintenance === null ? t.unknown : active ? t.maintenance : t.operational}
            </p>
          </div>
          {active && maintenance?.message && (
            <p className="mt-3 text-sm leading-relaxed text-muted-foreground">{maintenance.message}</p>
          )}
          {active && maintenance?.ends_at && (
            <p className="mt-2 text-xs text-muted-foreground">
              {t.maintenance_until.replace("{date}", formatDateTime(maintenance.ends_at, lang))}
            </p>
          )}
        </Card>

        <div className="mt-8">
          <Link href="/" className={buttonVariants({ variant: "secondary", size: "sm" })}>
            {t.back}
          </Link>
        </div>
      </section>
    </PublicShell>
  );
}
