import type { ReactNode } from "react";
import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import { fetchPublicPaymentMethods, type PublicPaymentMethod } from "@/lib/api";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { telegramBotUrl } from "@/lib/contact-links";
import { SiteHeader } from "@/components/public/site-header";
import { SiteFooter } from "@/components/public/site-footer";

interface PublicShellProps {
  children: ReactNode;
  paymentMethods?: PublicPaymentMethod[];
}

/** Shared public marketing shell; content stays visible without client-side hydration. */
export async function PublicShell({ children, paymentMethods }: PublicShellProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const branding = await fetchPublicBranding();
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;
  const methods = paymentMethods ?? await fetchPublicPaymentMethods().catch(() => []);
  const isAuthenticated = Boolean(session);
  const telegramUrl = branding.support_url ?? telegramBotUrl();

  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader
        brand={{ name: branding.name, logoUrl: branding.logo_url }}
        links={[
          { href: "/#features", label: t.public_site.nav.features },
          { href: "/#devices", label: t.public_site.nav.platforms },
          { href: "/#pricing", label: t.public_site.nav.pricing },
          { href: "/#faq", label: t.public_site.nav.faq },
          { href: "/terms", label: t.public_site.nav.documents },
        ]}
        labels={{
          nav: t.public_site.nav.label,
          telegram: t.public_site.nav.telegram,
          menuOpen: t.public_site.nav.menu_open,
          menuClose: t.public_site.nav.menu_close,
        }}
        headerCta={isAuthenticated ? t.public_site.nav.cabinet : t.public_site.nav.login}
        headerHref={isAuthenticated ? "/dashboard" : "/login"}
        telegramUrl={telegramUrl}
      />
      <main className="flex-1 pt-16">{children}</main>
      <SiteFooter
        lang={lang}
        t={t}
        branding={{ name: branding.name, logoUrl: branding.logo_url }}
        supportUrl={branding.support_url}
        paymentMethods={methods}
      />
    </div>
  );
}
