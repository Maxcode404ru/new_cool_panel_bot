import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { ForbiddenPage } from "@/components/pages/forbidden-page";
import { BoundaryHeader } from "@/components/layout/boundary-header";

export default async function ForbiddenBoundary() {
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
