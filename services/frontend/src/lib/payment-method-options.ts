import type { PublicPaymentMethodOption } from "./api/payment-methods.ts";

export interface PaymentMethodOptionGroup {
  coin: string;
  options: PublicPaymentMethodOption[];
  representative: PublicPaymentMethodOption;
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
      continue;
    }

    groups.set(coin, {
      coin,
      options: [option],
      representative: option,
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
