import type { PublicPaymentMethodOption } from "./api/payment-methods.ts";

export interface PaymentMethodOptionGroup {
  coin: string;
  options: PublicPaymentMethodOption[];
  representative: PublicPaymentMethodOption;
  minAmountRub: number;
}

export function paymentOptionCoin(optionKey: string): string | null {
  const coin = optionKey.split(":", 1)[0]?.trim().toUpperCase();
  return coin || null;
}

export function groupPaymentMethodOptions(
  options: readonly PublicPaymentMethodOption[],
): PaymentMethodOptionGroup[] {
  const groups = new Map<string, PaymentMethodOptionGroup>();

  for (const option of options) {
    const coin = paymentOptionCoin(option.option_key);
    if (!coin) continue;

    const existing = groups.get(coin);
    if (existing) {
      existing.options.push(option);
      existing.minAmountRub = Math.min(existing.minAmountRub, option.min_amount_rub);
      continue;
    }

    groups.set(coin, {
      coin,
      options: [option],
      representative: option,
      minAmountRub: option.min_amount_rub,
    });
  }

  return [...groups.values()];
}

export function selectedHeleketCoin(
  options: readonly PublicPaymentMethodOption[],
  selectedOption?: PublicPaymentMethodOption | null,
): string | null {
  return paymentOptionCoin(selectedOption?.option_key ?? "")
    ?? groupPaymentMethodOptions(options)[0]?.coin
    ?? null;
}
