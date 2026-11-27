import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { PlaceholderPage } from "@/components/cabinet/placeholder-page";

export default async function RestorePage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  return (
    <PlaceholderPage
      title={t.admin.btn_restore}
      t={t.placeholder}
      note={t.admin.placeholder_note}
    />
  );
}
