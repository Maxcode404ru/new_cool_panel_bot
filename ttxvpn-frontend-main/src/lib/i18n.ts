import ru from "@/locales/ru.json";
import en from "@/locales/en.json";

export const LOCALES = ["ru", "en"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "ru";

const translations = { ru, en } as const;
export type Translations = typeof ru;

export function getTranslations(lang: string): Translations {
  return translations[lang as Locale] ?? translations[DEFAULT_LOCALE];
}

export function isValidLocale(lang: string): lang is Locale {
  return (LOCALES as readonly string[]).includes(lang);
}
