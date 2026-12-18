import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { FileText } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicDocuments, fetchPublicInformationVisibility } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { buildPageMetadata } from "@/lib/seo";
import { publicDocumentPath } from "@/lib/public-documents";
import { PublicShell } from "@/components/public/public-shell";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.documents;
  const branding = await fetchPublicBranding();
  const [documents, visibility] = await Promise.all([
    fetchPublicDocuments(lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/documents",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    robots: visibility.documents && documents && documents.length > 0
      ? { index: true, follow: true }
      : { index: false, follow: true },
  });
}

export default async function DocumentsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.documents;
  const [documents, visibility] = await Promise.all([
    fetchPublicDocuments(lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);
  if (!visibility.documents) notFound();

  return (
    <PublicShell>
      <section className="mx-auto max-w-3xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        {documents === null ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.unavailable}</p>
        ) : documents.length === 0 ? (
          <p className="mt-10 text-sm text-muted-foreground">{t.empty}</p>
        ) : (
          <div className="mt-10 space-y-3">
            {documents.map((document) => (
              <Card key={document.slug} padding="sm" className="flex items-center justify-between gap-4">
                <div className="flex min-w-0 items-center gap-3">
                  <FileText size={18} className="shrink-0 text-accent-bright" aria-hidden="true" />
                  <h2 className="min-w-0 text-sm font-semibold">{document.name}</h2>
                </div>
                <Link href={publicDocumentPath(document.slug)} className={buttonVariants({ variant: "secondary", size: "xs", className: "shrink-0" })}>
                  {t.read}
                </Link>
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
