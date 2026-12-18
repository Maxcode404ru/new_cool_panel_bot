"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { type Locale } from "@/lib/i18n";
import { ASSETS } from "@/lib/assets";

const COOKIE_NAME = "twentur_lang";
const COOKIE_MAX_AGE = 60 * 60 * 24 * 365;

const FLAG_ICON: Record<Locale, string> = {
  ru: ASSETS.langRussian,
  en: ASSETS.langUsa,
};

interface LangSwitcherProps {
  lang: Locale;
  label: string;
}

export function LangSwitcher({ lang, label }: LangSwitcherProps) {
  const router = useRouter();
  // Keep the flag in sync with the click immediately; router.refresh() may
  // update the server-rendered props after the user has already seen the click.
  const [currentLang, setCurrentLang] = useState<Locale>(lang);

  useEffect(() => {
    setCurrentLang(lang);
  }, [lang]);

  function toggle() {
    const next: Locale = currentLang === "ru" ? "en" : "ru";
    const secureContext = window.location.protocol === "https:";
    const cookieAttributes = secureContext
      ? "; SameSite=None; Secure; Partitioned"
      : "; SameSite=Lax";
    document.cookie = `${COOKIE_NAME}=${next}; path=/; max-age=${COOKIE_MAX_AGE}${cookieAttributes}`;
    document.documentElement.lang = next;
    setCurrentLang(next);
    router.refresh();
  }

  return (
    <button
      onClick={toggle}
      title={label}
      aria-label={label}
      className="cursor-pointer hover:opacity-75 active:opacity-60 transition-opacity duration-150 leading-none"
    >
      <img src={FLAG_ICON[currentLang]} alt="" width={22} height={22} />
    </button>
  );
}
