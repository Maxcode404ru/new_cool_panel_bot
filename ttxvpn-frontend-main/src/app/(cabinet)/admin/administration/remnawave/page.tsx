import { cookies } from "next/headers";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { BackendError, fetchAdminRemnawaveSettings, fetchAdminRemnawaveSubscriptionPages } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { RemnawaveSettingsPanel } from "@/components/cabinet/admin/remnawave/remnawave-settings-panel";
import type { AdminRemnawaveSettings, AdminRemnawaveSubscriptionPage } from "@/lib/api";

type InitialError = "not_found" | "unavailable" | "fetch";

function mapError(err: unknown): InitialError {
  if (err instanceof BackendError && err.status === 404) return "not_found";
  if (err instanceof BackendError && (err.status === 502 || err.status === 503)) return "unavailable";
  return "fetch";
}

export default async function RemnawaveSettingsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;

  let settings: AdminRemnawaveSettings | null = null;
  let pages: AdminRemnawaveSubscriptionPage[] | null = null;
  let initialError: InitialError | null = null;

  if (token) {
    try {
      settings = await fetchAdminRemnawaveSettings(token);
    } catch (err) {
      await handleAuthorizationError(err);
      initialError = mapError(err);
    }

    try {
      pages = await fetchAdminRemnawaveSubscriptionPages(token);
    } catch (err) {
      await handleAuthorizationError(err);
      initialError ??= mapError(err);
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_remnawave_settings}</h1>
      <RemnawaveSettingsPanel initialSettings={settings} pages={pages} initialError={initialError} t={t.admin} />
    </div>
  );
}
