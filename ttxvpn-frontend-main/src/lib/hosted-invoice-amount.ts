import { formatRub } from "./format.ts";

const CURRENCY_CODE = /^[A-Z0-9]{2,16}$/;
const DECIMAL = /^\d+(?:\.\d+)?$/;

/**
 * Invoice amount line of a hosted checkout. RUB uses `formatRub`; a payer
 * currency (2328pay after the coin is chosen) keeps the backend decimal with
 * trailing zeros trimmed. Missing or malformed values show nothing.
 */
export function hostedInvoiceAmount(amount: string | number | null, currency: string | null | undefined): string | null {
  if (amount === null) return null;
  const code = (currency || "RUB").toUpperCase();
  const text = String(amount);
  if (!DECIMAL.test(text) || Number(text) <= 0) return null;
  if (code === "RUB") return formatRub(text);
  if (!CURRENCY_CODE.test(code)) return null;
  return `${text.includes(".") ? text.replace(/\.?0+$/, "") : text} ${code}`;
}
