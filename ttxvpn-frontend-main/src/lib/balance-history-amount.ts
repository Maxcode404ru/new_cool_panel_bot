import { formatRub } from "./format.ts";

export interface BalanceHistoryAmountSource {
  amount: string;
  usd_amount?: string | null;
  usd_rub_rate_at_payment?: string | null;
}

export function formatBalanceHistoryAmount(item: BalanceHistoryAmountSource, lang: "ru" | "en"): string {
  if (!item.usd_amount) {
    return formatRub(item.amount);
  }
  const sign = Number.parseFloat(item.amount) < 0 ? "-" : "";
  const usd = `${sign}$${Math.abs(Number.parseFloat(item.usd_amount)).toFixed(2)}`;
  if (lang === "ru" && item.usd_rub_rate_at_payment) {
    return `${usd} (${Number.parseFloat(item.usd_rub_rate_at_payment).toFixed(2)} ₽/$)`;
  }
  return usd;
}
