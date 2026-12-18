import type { Metadata } from "next";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { LoginScreen } from "@/components/pages/login-screen";
import { fetchAuthProviders, fetchTurnstileConfig } from "@/lib/api";
import { fetchPublicBranding } from "@/lib/api/branding";
import { PublicHeader } from "@/components/layout/public-header";
import { TurnstileProvider } from "@/components/security/turnstile-provider";

export const metadata: Metadata = {
  robots: { index: false, follow: true },
};

interface LoginPageProps {
  searchParams: Promise<{ error?: string; next?: string; reason?: string; until?: string }>;
}

export default async function LoginPage({ searchParams: searchParamsPromise }: LoginPageProps) {
  const lang = await getRequestLocale();
  const translations = getTranslations(lang);
  const searchParams = await searchParamsPromise;
  // Public endpoint — a failed fetch leaves provider availability unknown, so
  // the login screen can show the bot-code fallback without a page failure.
  const [providers, branding, turnstileConfig] = await Promise.all([
    fetchAuthProviders().catch(() => null),
    fetchPublicBranding(),
    fetchTurnstileConfig().catch(() => null),
  ]);

  return (
    <TurnstileProvider initialConfig={turnstileConfig} t={translations.turnstile}>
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
        providers={providers}
        banReason={searchParams.reason}
        banUntil={searchParams.until}
      />
    </TurnstileProvider>
  );
}
