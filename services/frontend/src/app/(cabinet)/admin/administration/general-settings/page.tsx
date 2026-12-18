import { cookies } from "next/headers";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchAdminAuthProviders,
  fetchAdminBrandingSettings,
  fetchAdminMaintenanceSettings,
  fetchAdminNotificationSettings,
  fetchAdminRateLimitSettings,
  fetchAdminSupportCategories,
  fetchAdminTelegramSettings,
  fetchAdminTurnstileSettings,
  fetchAdminUpdateSettings,
} from "@/lib/api";
import type {
  AdminMaintenanceSettings,
  AdminBrandingSettings,
  AdminNotificationSettings,
  AdminProviderOut,
  AdminRateLimitSettings,
  AdminTelegramSettings,
  AdminTurnstileSettings,
  AdminUpdateSettings,
} from "@/lib/api";
import { GeneralSettingsWorkspace } from "@/components/cabinet/admin/settings/general-settings-workspace";
import { parseGeneralSettingsSection } from "@/lib/admin-settings-sections";
import { FRONTEND_VERSION } from "@/lib/app-version";
import { handleAuthorizationError } from "@/lib/auth-guard";

interface GeneralSettingsPageProps {
  searchParams: Promise<{ section?: string }>;
}

export default async function GeneralSettingsPage({ searchParams: searchParamsPromise }: GeneralSettingsPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const searchParams = await searchParamsPromise;
  const section = parseGeneralSettingsSection(searchParams.section);

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  let providers: AdminProviderOut[] | null = null;
  let notifications: AdminNotificationSettings | null = null;
  let telegram: AdminTelegramSettings | null = null;
  let categories: string[] = [];
  let updates: AdminUpdateSettings | null = null;
  let maintenance: AdminMaintenanceSettings | null = null;
  let rateLimits: AdminRateLimitSettings | null = null;
  let turnstile: AdminTurnstileSettings | null = null;
  let branding: AdminBrandingSettings | null = null;

  if (token) {
    [providers, notifications, telegram, categories, updates, maintenance, rateLimits, turnstile, branding] = await Promise.all([
      fetchAdminAuthProviders(token).catch(handleAuthorizationError),
      fetchAdminNotificationSettings(token).catch(handleAuthorizationError),
      fetchAdminTelegramSettings(token).catch(handleAuthorizationError),
      fetchAdminSupportCategories(token).catch(handleAuthorizationError).then((value) => value ?? []),
      fetchAdminUpdateSettings(token).catch(handleAuthorizationError),
      fetchAdminMaintenanceSettings(token).catch(handleAuthorizationError),
      fetchAdminRateLimitSettings(token).catch(handleAuthorizationError),
      fetchAdminTurnstileSettings(token).catch(handleAuthorizationError),
      fetchAdminBrandingSettings(token).catch(handleAuthorizationError),
    ]);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_general_settings}</h1>
      <GeneralSettingsWorkspace
        initialSection={section}
        providers={providers}
        notifications={notifications}
        telegram={telegram}
        categories={categories}
        updates={updates}
        maintenance={maintenance}
        rateLimits={rateLimits}
        turnstile={turnstile}
        branding={branding}
        frontendVersion={FRONTEND_VERSION}
        lang={lang}
        t={t}
      />
    </div>
  );
}
