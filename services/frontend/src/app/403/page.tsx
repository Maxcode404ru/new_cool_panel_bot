import type { Metadata } from "next";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { ForbiddenPage } from "@/components/pages/forbidden-page";
import { BoundaryHeader } from "@/components/layout/boundary-header";

export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

export default async function Forbidden403Page() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  return (
    <>
      <BoundaryHeader lang={lang} t={t} />
      <main className="flex-1 pt-14 pb-24 lg:pb-0">
        <ForbiddenPage t={t.forbidden} />
      </main>
    </>
  );
}
