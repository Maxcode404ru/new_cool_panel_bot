import { cookies } from "next/headers";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminS3Settings } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { S3SettingsPanel } from "@/components/cabinet/admin/storage/s3-settings-panel";
import type { AdminS3Settings } from "@/lib/api";

export default async function S3StoragePage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  let settings: AdminS3Settings | null = null;

  if (token) {
    settings = await fetchAdminS3Settings(token).catch(handleAuthorizationError);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_s3_storage}</h1>
      <S3SettingsPanel initialSettings={settings} t={t.admin_s3} />
    </div>
  );
}
