import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { LoginScreen } from "@/components/pages/login-screen";
import { fetchAuthProviders } from "@/lib/api";
import { fetchPublicBranding } from "@/lib/api/branding";
import { PublicHeader } from "@/components/layout/public-header";

interface LoginPageProps {
  searchParams: Promise<{ error?: string; next?: string; reason?: string; until?: string }>;
}

export default async function LoginPage({ searchParams: searchParamsPromise }: LoginPageProps) {
  const lang = await getRequestLocale();
  const translations = getTranslations(lang);
  const searchParams = await searchParamsPromise;
  // Public endpoint — a failed fetch just means no external-login buttons
  // render (Telegram alone still works), not a page-wide failure.
  const [providers, branding] = await Promise.all([
    fetchAuthProviders().catch(() => []),
    fetchPublicBranding(),
  ]);

  return (
    <>
      <PublicHeader
        lang={lang}
        t={translations}
        branding={{ name: branding.name, logoUrl: branding.logo_url }}
        showLogin={false}
      />
      <LoginScreen
        lang={lang}
        errorParam={searchParams.error}
        next={searchParams.next}
        telegramCodeOnly={process.env.TELEGRAM_LOGIN_CODE_ONLY === "true"}
        providers={providers}
        banReason={searchParams.reason}
        banUntil={searchParams.until}
      />
    </>
  );
}
