import type { Metadata } from "next";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { ServiceUnavailablePage } from "@/components/pages/service-unavailable-page";
import { sanitizeReturnPath } from "@/lib/return-path";
import { BoundaryHeader } from "@/components/layout/boundary-header";
import { fetchPublicMaintenance } from "@/lib/api";

interface Page503Props {
  searchParams: Promise<{ from?: string }>;
}

export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

export default async function ServiceUnavailable503Page({ searchParams }: Page503Props) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const { from } = await searchParams;
  const maintenance = await fetchPublicMaintenance(lang).catch(() => null);
  return (
    <>
      <BoundaryHeader lang={lang} t={t} />
      <main className="flex-1 pt-14 pb-24 lg:pb-0">
        <ServiceUnavailablePage
          t={t.service_unavailable}
          returnTo={sanitizeReturnPath(from)}
          maintenance={maintenance?.active ? maintenance : null}
          lang={lang}
        />
      </main>
    </>
  );
}
