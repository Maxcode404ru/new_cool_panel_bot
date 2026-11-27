import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { fetchNews, fetchPublicFaq, fetchPublicDocumentsWithDetails, fetchPublicInformationVisibility } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { InformationTabs } from "@/components/information/information-tabs";
import { parseInformationTab } from "@/lib/information-tabs";
import { BoundaryHeader } from "@/components/layout/boundary-header";
import { PageFadeIn } from "@/components/cabinet/page-fade-in";

interface InformationPageProps {
  searchParams: Promise<{ tab?: string; document?: string }>;
}

export default async function InformationPage({ searchParams: searchParamsPromise }: InformationPageProps) {
  const lang = await getRequestLocale();
  const translations = getTranslations(lang);
  const t = translations.information;
  const searchParams = await searchParamsPromise;
  const tab = parseInformationTab(searchParams.tab ?? (searchParams.document ? "documents" : undefined));

  const [news, faq, documents, visibility] = await Promise.all([
    fetchNews().catch(() => null),
    fetchPublicFaq(lang).catch(() => null),
    fetchPublicDocumentsWithDetails(lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);

  return (
    <>
      <BoundaryHeader lang={lang} t={translations} />
      <PageFadeIn>
        <main className="min-h-screen px-6 pb-24 pt-20 lg:pb-12">
          <div className="max-w-3xl mx-auto">
            <h1 className="text-2xl font-bold tracking-tight mb-6">{t.page_title}</h1>
            <InformationTabs
              tab={tab}
              initialDocumentSlug={searchParams.document}
              basePath="/information"
              news={news}
              faq={faq}
              documents={documents}
              lang={lang}
              t={t}
              visibility={visibility}
            />
          </div>
        </main>
      </PageFadeIn>
    </>
  );
}
