import "server-only";
import { headers } from "next/headers";
import { DEFAULT_LOCALE, isValidLocale, type Locale } from "@/lib/i18n";

export async function getRequestLocale(): Promise<Locale> {
  const raw = (await headers()).get("x-twentur-locale") ?? DEFAULT_LOCALE;
  return isValidLocale(raw) ? raw : DEFAULT_LOCALE;
}
