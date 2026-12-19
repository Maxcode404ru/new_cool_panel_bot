import type { Metadata } from "next";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { NotFoundPage } from "@/components/pages/not-found-page";
import { BoundaryHeader } from "@/components/layout/boundary-header";

export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

export default async function NotFound() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  return (
    <>
      <BoundaryHeader lang={lang} t={t} />
      <main className="flex-1 pt-14 pb-24 lg:pb-0">
        <NotFoundPage t={t.not_found} />
      </main>
    </>
  );
}
