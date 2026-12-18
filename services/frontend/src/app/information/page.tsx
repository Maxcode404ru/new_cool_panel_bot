import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { FileText } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicInformationVisibility } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { buildPageMetadata } from "@/lib/seo";
import { isLegalDocumentSlug, publicDocumentPath } from "@/lib/public-documents";
import { PublicShell } from "@/components/public/public-shell";
import { JsonLd } from "@/components/public/json-ld";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface InformationPageProps {
  searchParams: Promise<{ tab?: string; document?: string }>;
}

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.information;
  const branding = await fetchPublicBranding();
  return buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/information",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
  });
}

export default async function InformationPage({ searchParams: searchParamsPromise }: InformationPageProps) {
  const searchParams = await searchParamsPromise;
  if (searchParams.document) {
    const document = searchParams.document;
    if (isLegalDocumentSlug(document)) permanentRedirect(publicDocumentPath(document));
    permanentRedirect(`/documents/${encodeURIComponent(document)}`);
  }
  if (searchParams.tab === "news") permanentRedirect("/news");
  if (searchParams.tab === "faq") permanentRedirect("/faq");
  if (searchParams.tab === "documents") permanentRedirect("/documents");

  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.information;
  const branding = await fetchPublicBranding();
  const visibility = await fetchPublicInformationVisibility()
    .catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY);
  if (!visibility.documents) notFound();

  const collectionPage = {
    "@context": "https://schema.org",
    "@type": "CollectionPage",
    name: t.title,
    description: t.meta_description,
    inLanguage: lang,
    publisher: { "@type": "Organization", name: branding.name },
  };

  return (
    <PublicShell>
      <JsonLd data={collectionPage} />
      <section className="mx-auto max-w-4xl px-4 py-14 sm:px-6 sm:py-20">
        <p className="text-xs font-medium text-muted-foreground">{t.meta_title}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{t.title}</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-muted-foreground sm:text-base">{t.subtitle}</p>

        <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Card className="flex h-full flex-col">
            <FileText size={20} className="text-accent-bright" aria-hidden="true" />
            <h2 className="mt-4 text-base font-semibold">{t.documents_title}</h2>
            <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{t.documents_description}</p>
            <div className="mt-auto pt-5">
              <Link href="/documents" className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full" })}>
                {t.open}
              </Link>
            </div>
          </Card>
        </div>
      </section>
    </PublicShell>
  );
}
