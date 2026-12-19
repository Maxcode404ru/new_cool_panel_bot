import { ASSETS } from "@/lib/assets";

interface PaymentMethodIconRule {
  asset: string;
  tokens: string[];
}

const PAYMENT_METHOD_ICON_RULES: PaymentMethodIconRule[] = [
  {
    asset: ASSETS.paymentSbp,
    tokens: ["sbp", "сбп", "qr-код", "qr code"],
  },
  {
    asset: ASSETS.paymentMir,
    tokens: ["mir", "card_mir", "карты рф", "россий", "russian", "russia"],
  },
  {
    asset: ASSETS.paymentVisa,
    tokens: ["world", "visa", "mastercard", "карта мира"],
  },
  {
    asset: ASSETS.paymentTether,
    tokens: ["tether", "usdt", "crypto", "крипт"],
  },
];

/** Resolves the approved local asset for a payment method from backend data. */
export function getPaymentMethodIcon(provider = "", methodKey = "", label = ""): string | null {
  const haystack = `${provider} ${methodKey} ${label}`.toLocaleLowerCase("ru-RU");

  if (provider === "stars" || methodKey === "stars") {
    return ASSETS.paymentStars;
  }

  if (provider === "heleket") {
    return ASSETS.paymentTether;
  }

  if (methodKey === "world_card" || (provider === "platega" && methodKey === "card")) {
    return ASSETS.paymentVisa;
  }

  return PAYMENT_METHOD_ICON_RULES.find((rule) => rule.tokens.some((token) => haystack.includes(token)))?.asset ?? null;
}
