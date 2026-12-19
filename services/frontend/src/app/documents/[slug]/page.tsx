import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { ChevronLeft } from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicDocument, fetchPublicInformationVisibility } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { buildPageMetadata } from "@/lib/seo";
import { absoluteSiteUrl } from "@/lib/site-url";
import { markdownExcerpt } from "@/lib/markdown-plain-text";
import { formatDate } from "@/lib/format";
import { isLegalDocumentSlug, publicDocumentPath } from "@/lib/public-documents";
import { PublicShell } from "@/components/public/public-shell";
import { JsonLd } from "@/components/public/json-ld";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { buttonVariants } from "@/components/ui/button-variants";

interface DocumentPageProps {
  params: Promise<{ slug: string }>;
}

export async function generateMetadata({ params }: DocumentPageProps): Promise<Metadata> {
  const { slug } = await params;
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.documents;
  if (isLegalDocumentSlug(slug)) return { title: t.meta_title, robots: { index: false, follow: true } };
  const branding = await fetchPublicBranding();
  const [document, visibility] = await Promise.all([
    fetchPublicDocument(slug, lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);
  if (!document || !visibility.documents) return { title: t.meta_title, robots: { index: false, follow: false } };
  return buildPageMetadata({
    title: document.name,
    description: markdownExcerpt(document.body, t.meta_description),
    path: `/documents/${document.slug}`,
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
    type: "article",
  });
}

export default async function DocumentPage({ params }: DocumentPageProps) {
  const { slug } = await params;
  if (isLegalDocumentSlug(slug)) permanentRedirect(publicDocumentPath(slug));
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.documents;
  const branding = await fetchPublicBranding();
  const [document, visibility] = await Promise.all([
    fetchPublicDocument(slug, lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);
  if (!document || !visibility.documents) notFound();

  const webPage = {
    "@context": "https://schema.org",
    "@type": "WebPage",
    name: document.name,
    description: markdownExcerpt(document.body, t.meta_description),
    url: absoluteSiteUrl(`/documents/${document.slug}`),
    inLanguage: lang,
    dateModified: document.updated_at,
    publisher: { "@type": "Organization", name: branding.name },
  };

  return (
    <PublicShell>
      <JsonLd data={webPage} />
      <article className="mx-auto max-w-3xl px-4 py-14 sm:px-6 sm:py-20">
        <Link href="/documents" className="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground">
          <ChevronLeft size={14} aria-hidden="true" />
          {t.back}
        </Link>
        <p className="mt-6 text-xs font-medium text-muted-foreground">{t.eyebrow}</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">{document.name}</h1>
        <p className="mt-3 text-xs text-muted-foreground">{t.updated}: {formatDate(document.updated_at, lang)}</p>
        <div className="mt-8 rounded-xl border border-border/60 bg-muted/40 p-5 sm:p-6">
          <MarkdownContent className="text-sm leading-relaxed">{document.body}</MarkdownContent>
        </div>
        <div className="mt-8">
          <Link href="/documents" className={buttonVariants({ variant: "secondary", size: "sm" })}>
            {t.back}
          </Link>
        </div>
      </article>
    </PublicShell>
  );
}
