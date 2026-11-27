import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminReferralSettings } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { ReferralSettingsPanel } from "@/components/cabinet/admin/referral-program/referral-settings-panel";

export default async function ReferralProgramPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const settings = await fetchAdminReferralSettings(token).catch(handleAuthorizationError);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_referral_program}</h1>
      <ReferralSettingsPanel initialSettings={settings} lang={lang} t={t.admin_referral_program} />
    </div>
  );
}
