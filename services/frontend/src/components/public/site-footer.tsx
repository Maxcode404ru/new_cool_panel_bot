import Link from "next/link";
import { BrandMark } from "@/components/branding/brand-mark";
import { LangSwitcher } from "@/components/layout/lang-switcher";
import { PaymentMethodsRow } from "@/components/public/payment-methods-row";
import type { Locale, Translations } from "@/lib/i18n";
import type { PublicPaymentMethod } from "@/lib/api";

interface SiteFooterProps {
  lang: Locale;
  t: Translations;
  branding: { name: string; logoUrl: string | null };
  supportUrl: string | null;
  paymentMethods: PublicPaymentMethod[];
}

const FOOTER_LINK =
  "rounded-md transition-colors hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background";

export function SiteFooter({ lang, t, branding, supportUrl, paymentMethods }: SiteFooterProps) {
  const year = new Date().getFullYear();
  const f = t.public_site.footer;

  return (
    <footer className="mt-auto border-t border-border/60">
      <div className="mx-auto w-full max-w-6xl px-4 py-9 sm:px-6">
        <div className="grid gap-8 lg:grid-cols-[1fr_auto] lg:items-start lg:gap-12">
          <div className="min-w-0">
            <Link
              href="/"
              className="inline-flex min-w-0 items-center gap-2.5 rounded-md transition-opacity hover:opacity-80 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background"
            >
              <BrandMark name={branding.name} logoUrl={branding.logoUrl} size={30} />
              <span className="truncate text-base font-extrabold tracking-[0.03em] text-foreground">
                {branding.name}
              </span>
            </Link>
            <p className="mt-3 max-w-sm text-sm text-muted-foreground">{f.tagline}</p>
          </div>

          <div className="flex min-w-0 flex-col gap-5 lg:items-end">
            {paymentMethods.length > 0 && (
              <div role="group" aria-label={f.payments_label}>
                <p className="mb-2 text-xs text-muted-foreground lg:text-right">{f.payments_label}</p>
                <PaymentMethodsRow methods={paymentMethods} lang={lang} className="justify-start lg:justify-end" />
              </div>
            )}
            <nav
              aria-label={f.links_label}
              className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted-foreground lg:justify-end"
            >
              {supportUrl && (
                <a href={supportUrl} target="_blank" rel="noopener noreferrer" className={FOOTER_LINK}>
                  {f.support}
                </a>
              )}
              <Link href="/terms" className={FOOTER_LINK}>
                {f.terms}
              </Link>
              <Link href="/privacy" className={FOOTER_LINK}>
                {f.privacy}
              </Link>
            </nav>
          </div>
        </div>

        <div className="mt-8 grid gap-3 border-t border-border/60 pt-5 text-xs text-muted-foreground sm:grid-cols-[1fr_auto_1fr] sm:items-center sm:gap-4">
          <p className="text-center sm:text-left">
            © {year} {branding.name}. {f.rights}
          </p>
          <p className="text-center sm:justify-self-center">
            Powered by{" "}
            <a
              href="https://twentur.com/"
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-md text-accent-bright transition-colors duration-150 hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background"
            >
              TWENTUR
            </a>
          </p>
          <div className="flex justify-center sm:justify-self-end">
            <LangSwitcher lang={lang} label={t.common.switch_language_label} />
          </div>
        </div>
      </div>
    </footer>
  );
}
