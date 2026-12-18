import type { CabinetPlan } from "./api/plans";
import type { Locale } from "./i18n";

export interface LandingFaqSourceItem {
  id: string | number;
  question: string;
  answer: string;
}

export interface LandingFaqItem {
  id: string;
  question: string;
  answer: string;
}

export interface DeviceLimitAnswerCopy {
  template: string;
  plan: string;
  separator: string;
  units: {
    one: string;
    few: string;
    many: string;
    other: string;
  };
}

/** Case-, punctuation- and ё-insensitive question comparison. */
export function normalizeLandingFaqText(value: string): string {
  return value
    .toLocaleLowerCase("ru-RU")
    .replace(/ё/g, "е")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

const HIDDEN_LANDING_FAQ_QUESTIONS = new Set([
  "что делать если подписка не обновляется",
  "what should i do if my subscription does not update",
  "what to do if my subscription does not update",
  "what should i do if my subscription is not updated",
]);

export function shouldHideLandingFaqQuestion(question: string): boolean {
  const normalized = normalizeLandingFaqText(question);
  if (!normalized) return false;
  if (HIDDEN_LANDING_FAQ_QUESTIONS.has(normalized)) return true;
  if (normalized.includes("подписка не обновляется")) return true;
  return /subscription\b.*\b(?:not|isn t|doesn t)\b.*\b(?:updat|renew)/.test(normalized)
    || /subscription\b.*\bnot being (?:updated|renewed)\b/.test(normalized);
}

export function isDeviceLimitLandingFaqQuestion(question: string): boolean {
  const normalized = normalizeLandingFaqText(question);
  if (normalized.includes("на скольких устройствах") && normalized.includes("vpn")) return true;
  return normalized.includes("how many devices") && (normalized.includes("vpn") || normalized.includes("use"));
}

function fillTemplate(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) => values[key] ?? match);
}

/** Builds the FAQ answer from public plan limits and localized copy templates. */
export function buildDeviceLimitAnswer(
  plans: CabinetPlan[],
  lang: Locale,
  copy: DeviceLimitAnswerCopy,
): string | null {
  const entries = plans
    .map((plan) => ({
      name: plan.display_name?.trim() || plan.name.trim(),
      devices: Math.max(0, Math.round(plan.device_limit)),
    }))
    .filter((entry) => entry.name.length > 0 && Number.isFinite(entry.devices) && entry.devices > 0);

  if (entries.length === 0) return null;

  const pluralRules = new Intl.PluralRules(lang === "ru" ? "ru-RU" : "en-US");
  const parts = entries.map((entry) => {
    const form = pluralRules.select(entry.devices) as keyof DeviceLimitAnswerCopy["units"];
    const unit = copy.units[form] ?? copy.units.other ?? copy.units.one;
    return fillTemplate(copy.plan, {
      plan: entry.name,
      count: String(entry.devices),
      unit,
    });
  });
  return fillTemplate(copy.template, { plans: parts.join(copy.separator) });
}

/** Removes landing-hidden questions and substitutes the adaptive device answer. */
export function prepareLandingFaq(
  items: LandingFaqSourceItem[],
  plans: CabinetPlan[],
  lang: Locale,
  deviceAnswerCopy: DeviceLimitAnswerCopy,
): LandingFaqItem[] {
  const deviceAnswer = buildDeviceLimitAnswer(plans, lang, deviceAnswerCopy);
  return items
    .filter((item) => !shouldHideLandingFaqQuestion(item.question))
    .map((item) => ({
      id: String(item.id),
      question: item.question.trim(),
      answer:
        isDeviceLimitLandingFaqQuestion(item.question) && deviceAnswer
          ? deviceAnswer
          : item.answer.trim(),
    }))
    .filter((item) => item.question.length > 0 && item.answer.length > 0);
}

/** Uses backend FAQ when it has usable items; otherwise falls back to localized questions. */
export function resolveLandingFaq({
  backendItems,
  fallbackItems,
  plans,
  lang,
  deviceAnswerCopy,
}: {
  backendItems: LandingFaqSourceItem[] | null;
  fallbackItems: LandingFaqSourceItem[];
  plans: CabinetPlan[];
  lang: Locale;
  deviceAnswerCopy: DeviceLimitAnswerCopy;
}): LandingFaqItem[] {
  const backend = prepareLandingFaq(backendItems ?? [], plans, lang, deviceAnswerCopy);
  if (backend.length > 0) return backend;
  return prepareLandingFaq(fallbackItems, plans, lang, deviceAnswerCopy);
}
