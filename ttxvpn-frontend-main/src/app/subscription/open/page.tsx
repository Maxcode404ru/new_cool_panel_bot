import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { NativeConnectionRedirect } from "@/components/pages/native-connection-redirect";

export default async function NativeConnectionRedirectPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).subscription.connection_guide;

  return (
    <NativeConnectionRedirect
      openingLabel={t.native_link_opening}
      invalidLabel={t.native_link_invalid}
      fallbackLabel={t.native_link_fallback}
      clientFallbackLabel={t.native_link_client_fallback}
    />
  );
}
