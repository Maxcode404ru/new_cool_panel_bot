import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { PlaceholderPage } from "@/components/cabinet/placeholder-page";

export default async function PinnedMessagesPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  return (
    <PlaceholderPage
      title={t.admin.btn_pinned_messages}
      t={t.placeholder}
      note={t.admin.placeholder_note}
    />
  );
}
