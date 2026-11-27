import Link from "next/link";
import { LogIn } from "lucide-react";
import { LangSwitcher } from "@/components/layout/lang-switcher";
import { BrandMark } from "@/components/branding/brand-mark";
import { buttonVariants } from "@/components/ui/button-variants";
import type { Locale, Translations } from "@/lib/i18n";

interface PublicHeaderProps {
  lang: Locale;
  t: Translations;
  branding: { name: string; logoUrl: string | null };
  showLogin?: boolean;
}

export function PublicHeader({ lang, t, branding, showLogin = true }: PublicHeaderProps) {
  return (
    <header className="fixed left-0 right-0 top-0 z-50 border-b border-border/50 bg-background/80 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <Link
          href="/login"
          className="flex min-w-0 max-w-full shrink-0 items-center gap-2 transition-opacity hover:opacity-80"
        >
          <BrandMark name={branding.name} logoUrl={branding.logoUrl} size={28} />
          <span className="hidden max-w-xs truncate text-sm font-semibold tracking-widest text-foreground sm:inline">
            {branding.name}
          </span>
        </Link>

        <div className="flex shrink-0 items-center gap-2">
          {showLogin && (
            <Link href="/login" className={buttonVariants({ variant: "secondary", size: "xs" })}>
              <LogIn size={16} />
              {t.login.login_button}
            </Link>
          )}
          <div className="flex h-9 w-9 items-center justify-center">
            <LangSwitcher lang={lang} label={t.common.switch_language_label} />
          </div>
        </div>
      </div>
    </header>
  );
}
