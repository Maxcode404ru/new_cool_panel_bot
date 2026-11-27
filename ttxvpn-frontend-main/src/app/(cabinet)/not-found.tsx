import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { NotFoundPage } from "@/components/pages/not-found-page";

export default async function CabinetNotFound() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  return (
    <div className="-my-8">
      <NotFoundPage t={t.not_found} />
    </div>
  );
}
