import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { PlaceholderPage } from "@/components/cabinet/placeholder-page";

export default async function AccessRolesPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  return (
    <PlaceholderPage
      title={t.admin.btn_access_roles}
      t={t.placeholder}
      note={t.admin.placeholder_note}
    />
  );
}
