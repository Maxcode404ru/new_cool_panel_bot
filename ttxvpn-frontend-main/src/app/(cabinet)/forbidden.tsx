import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { ForbiddenPage } from "@/components/pages/forbidden-page";

export default async function CabinetForbidden() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  return (
    <div className="-my-8">
      <ForbiddenPage t={t.forbidden} />
    </div>
  );
}
