import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { fetchNews, fetchPublicFaq, fetchPublicDocumentsWithDetails, fetchPublicInformationVisibility } from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { InformationTabs } from "@/components/information/information-tabs";
import { parseInformationTab } from "@/lib/information-tabs";

interface InfoPageProps {
  searchParams: Promise<{ tab?: string; document?: string }>;
}

export default async function InfoPage({ searchParams: searchParamsPromise }: InfoPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).information;
  const searchParams = await searchParamsPromise;
  const tab = parseInformationTab(searchParams.tab ?? (searchParams.document ? "documents" : undefined));

  const [news, faq, documents, visibility] = await Promise.all([
    fetchNews().catch(() => null),
    fetchPublicFaq(lang).catch(() => null),
    fetchPublicDocumentsWithDetails(lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
  ]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>
      <InformationTabs
        tab={tab}
        initialDocumentSlug={searchParams.document}
        basePath="/info"
        news={news}
        faq={faq}
        documents={documents}
        lang={lang}
        t={t}
        visibility={visibility}
      />
    </div>
  );
}
